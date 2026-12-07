"""Tree nodes for the site hierarchy.

One call to get_children() returns all child nodes of one node, counts included. The counts are correlated
subqueries on the child querysets, so an expand costs a fixed number of queries no matter how many
children it has. Subtrees of regions, site groups and locations use the MPTT columns (tree_id, lft, rght).
"""
from dataclasses import dataclass, field
from functools import cached_property
from urllib.parse import urlencode

from django.contrib.contenttypes.models import ContentType
from django.db.models import Exists, F, Func, IntegerField, OuterRef, Subquery
from django.urls import reverse

from dcim.models import Device, Location, Rack, Region, Site, SiteGroup
from extras.models import CustomField, Tag

COUNT_KEYS = ('sites', 'locations', 'racks', 'devices')
LIST_VIEWS = {
    'sites': 'dcim:site_list',
    'locations': 'dcim:location_list',
    'racks': 'dcim:rack_list',
    'devices': 'dcim:device_list',
}

MODELS = {'sites': Site, 'locations': Location, 'racks': Rack, 'devices': Device}

# Pseudo nodes for sites that have no region (or no site group)
NO_REGION = 'noregion'
NO_GROUP = 'nogroup'

KINDS = {
    'region': Region,
    'sitegroup': SiteGroup,
    'site': Site,
    'location': Location,
    'rack': Rack,
}


@dataclass
class Count:
    value: int
    url: str


@dataclass
class Tagged:
    """Objects carrying the selected tag, per count key, in the subtree including the node."""
    counts: dict

    @property
    def total(self):
        return sum(self.counts.values())

    @property
    def title(self):
        return ', '.join(f'{v} {TAG_LABELS[k][v != 1]}' for k, v in self.counts.items() if v)


@dataclass
class Node:
    kind: str
    pk: object
    label: str
    url: str | None = None
    status: str | None = None
    status_color: str | None = None
    counts: dict = field(default_factory=dict)
    has_children: bool = False
    more: int = 0  # set on the "N more" placeholder node
    query: str = ''  # tag selection, passed on to the children request
    tagged: Tagged | None = None  # only with a tag selection
    tags: list = field(default_factory=list)  # the selected tag, if the object itself carries it

    @property
    def count_list(self):
        return [self.counts.get(k) for k in COUNT_KEYS]

    @property
    def children_url(self):
        url = reverse('plugins:netbox_location_tree:children', kwargs={'kind': self.kind, 'pk': self.pk})
        return f'{url}?{self.query}' if self.query else url

    @property
    def icon(self):
        return {
            'region': 'mdi-earth',
            'sitegroup': 'mdi-folder-outline',
            'site': 'mdi-domain',
            'location': 'mdi-floor-plan',
            'rack': 'mdi-server',
            NO_REGION: 'mdi-help-circle-outline',
            NO_GROUP: 'mdi-help-circle-outline',
        }.get(self.kind, 'mdi-circle-small')


def _count(qs, **filters):
    """Correlated COUNT(*) subquery without GROUP BY."""
    return Subquery(
        qs.filter(**filters).order_by().annotate(n=Func(F('pk'), function='COUNT')).values('n'),
        output_field=IntegerField(),
    )


def _subtree(prefix):
    """Filters that match rows whose `prefix` node lies in the subtree of the outer MPTT node."""
    return {
        f'{prefix}tree_id': OuterRef('tree_id'),
        f'{prefix}lft__gte': OuterRef('lft'),
        f'{prefix}lft__lte': OuterRef('rght'),
    }


def _list_url(key, **params):
    """URL of a core list view (count key or view name) with filter params."""
    return reverse(LIST_VIEWS.get(key, key)) + '?' + urlencode(params)


TAG_LABELS = {'sites': ('site', 'sites'), 'locations': ('location', 'locations'), 'racks': ('rack', 'racks'),
              'devices': ('device', 'devices')}

SELF = {'pk': OuterRef('pk')}


def _scopes(kind):
    """Per count key: filters that match the objects below a node of this kind (correlated to the node).

    Keys missing here are not counted for the kind. `self_key` is the key the node itself belongs to; it
    counts only for tagged objects (a tagged site counts on its own row).
    """
    if kind in ('region', 'sitegroup'):
        f = 'region' if kind == 'region' else 'group'
        site = _subtree(f'site__{f}__')
        return {'sites': _subtree(f'{f}__'), 'locations': site, 'racks': site, 'devices': site}, None
    if kind == 'site':
        site = {'site': OuterRef('pk')}
        return {'locations': site, 'racks': site, 'devices': site}, 'sites'
    if kind == 'location':
        below = {'tree_id': OuterRef('tree_id'), 'lft__gt': OuterRef('lft'), 'lft__lt': OuterRef('rght')}
        loc = _subtree('location__')
        return {'locations': below, 'racks': loc, 'devices': loc}, 'locations'
    if kind == 'rack':
        return {'devices': {'rack': OuterRef('pk')}}, 'racks'
    raise ValueError(kind)


class TreeBuilder:
    def __init__(self, user, max_children=500, tag=None, region_status_field='status'):
        self.user = user
        self.region_status_field = region_status_field
        self.max_children = max_children
        self.tag = tag  # slug; objects carrying it are counted in the "Tagged" column
        self.query = urlencode({'tag': tag}) if tag else ''
        self.tag_obj = Tag.objects.get(slug=tag) if tag else None

    def qs(self, model):
        return model.objects.restrict(self.user, 'view')

    def tagged_qs(self, key):
        return self.qs(MODELS[key]).filter(tags__slug=self.tag)

    # Annotated child querysets per kind

    def annotated(self, kind, **filters):
        scopes, self_key = _scopes(kind)
        ann = {f'n_{k}': _count(self.qs(MODELS[k]), **f) for k, f in scopes.items()}
        qs = self.qs(KINDS[kind]).filter(**filters)
        if self.tag:
            for k, f in scopes.items():
                if k == self_key:  # location: the subtree including the location itself
                    f = _subtree('')
                ann[f't_{k}'] = _count(self.tagged_qs(k), **f)
            if self_key and f't_{self_key}' not in ann:
                ann[f't_{self_key}'] = _count(self.tagged_qs(self_key), **SELF)
            ann['own_tag'] = Exists(KINDS[kind].objects.filter(pk=OuterRef('pk'), tags__slug=self.tag))
        return qs.annotate(**ann).order_by('name')

    def regions(self, **filters):
        return self.annotated('region', **filters)

    def sitegroups(self, **filters):
        return self.annotated('sitegroup', **filters)

    def sites(self, **filters):
        return self.annotated('site', **filters)

    def locations(self, **filters):
        return self.annotated('location', **filters)

    def racks(self, **filters):
        return self.annotated('rack', **filters)

    # Nodes

    def _node(self, kind, obj, list_params, **kw):
        keys = [k for k in COUNT_KEYS if hasattr(obj, f'n_{k}')]
        node = Node(
            kind, obj.pk, obj.name, obj.get_absolute_url(),
            counts={k: Count(getattr(obj, f'n_{k}'), _list_url(k, **list_params)) for k in keys},
            query=self.query, **kw,
        )
        if self.tag:
            node.tagged = Tagged({k: getattr(obj, f't_{k}') for k in COUNT_KEYS if hasattr(obj, f't_{k}')})
            node.tags = [self.tag_obj] if obj.own_tag else []
        return node

    def _status(self, obj):
        return {'status': obj.get_status_display(), 'status_color': obj.get_status_color()}

    @cached_property
    def region_status_cf(self):
        """The region custom field shown as status badge (a selection field with a choice set), or None."""
        if not self.region_status_field:
            return None
        return CustomField.objects.filter(
            name=self.region_status_field, object_types=ContentType.objects.get_for_model(Region),
        ).select_related('choice_set').first()

    def _region_status(self, r):
        cf = self.region_status_cf
        value = r.custom_field_data.get(cf.name) if cf else None
        if not value:
            return {}
        return {'status': cf.get_choice_label(value), 'status_color': cf.get_choice_color(value) or 'gray'}

    def region_node(self, r):
        return self._node('region', r, {'region_id': r.pk}, has_children=r.rght - r.lft > 1 or r.n_sites > 0,
                          **self._region_status(r))

    def sitegroup_node(self, g):
        return self._node('sitegroup', g, {'site_group_id': g.pk}, has_children=g.rght - g.lft > 1 or g.n_sites > 0)

    def site_node(self, s):
        return self._node('site', s, {'site_id': s.pk}, has_children=s.n_locations > 0 or s.n_racks > 0,
                          **self._status(s))

    def location_node(self, loc):
        node = self._node('location', loc, {'location_id': loc.pk},
                          has_children=loc.n_locations > 0 or loc.n_racks > 0, **self._status(loc))
        node.counts['locations'].url = _list_url('locations', ancestor_id=loc.pk)
        return node

    def rack_node(self, rack):
        return self._node('rack', rack, {'rack_id': rack.pk}, **self._status(rack))

    def _no_parent_node(self, kind, label, filter_key, param):
        sites = {f'{filter_key}__isnull': True}
        below = {f'site__{filter_key}__isnull': True}
        if not self.qs(Site).filter(**sites).exists():
            return None
        counts, tagged = {}, {}
        for k in COUNT_KEYS:
            f = sites if k == 'sites' else below
            counts[k] = Count(self.qs(MODELS[k]).filter(**f).count(), _list_url(k, **{param: 'null'}))
            if self.tag:
                tagged[k] = self.tagged_qs(k).filter(**f).count()
        return Node(kind, 0, label, counts=counts, has_children=True, query=self.query,
                    tagged=Tagged(tagged) if self.tag else None)

    def _take(self, qs, make, more_url):
        """Nodes for the first max_children rows, plus a placeholder pointing to the full list."""
        rows = list(qs[:self.max_children + 1])
        nodes = [make(o) for o in rows[:self.max_children]]
        if len(rows) > self.max_children:
            total = qs.count()
            nodes.append(Node('more', 0, '', more_url, more=total - self.max_children))
        return nodes

    def roots(self, by='region'):
        if by == 'group':
            nodes = self._take(self.sitegroups(parent__isnull=True), self.sitegroup_node,
                               reverse('dcim:sitegroup_list'))
            extra = self._no_parent_node(NO_GROUP, 'Sites without group', 'group', 'site_group_id')
        else:
            nodes = self._take(self.regions(parent__isnull=True), self.region_node, reverse('dcim:region_list'))
            extra = self._no_parent_node(NO_REGION, 'Sites without region', 'region', 'region_id')
        return nodes + ([extra] if extra else [])

    def node(self, kind, pk):
        """The annotated node of one object, or None if it does not exist or is not visible."""
        obj = self.annotated(kind, pk=pk).first()
        return getattr(self, f'{kind}_node')(obj) if obj else None

    def children(self, kind, obj=None):
        """Child nodes of a node. obj is the model instance, None for the pseudo nodes."""
        if kind == 'region':
            return (
                self._take(self.regions(parent=obj), self.region_node, _list_url('dcim:region_list', parent_id=obj.pk))
                + self._take(self.sites(region=obj), self.site_node, _list_url('sites', region_id=obj.pk))
            )
        if kind == 'sitegroup':
            return (
                self._take(self.sitegroups(parent=obj), self.sitegroup_node,
                           _list_url('dcim:sitegroup_list', parent_id=obj.pk))
                + self._take(self.sites(group=obj), self.site_node, _list_url('sites', site_group_id=obj.pk))
            )
        if kind == NO_REGION:
            return self._take(self.sites(region__isnull=True), self.site_node, _list_url('sites', region_id='null'))
        if kind == NO_GROUP:
            return self._take(self.sites(group__isnull=True), self.site_node,
                              _list_url('sites', site_group_id='null'))
        if kind == 'site':
            return (
                self._take(self.locations(site=obj, parent__isnull=True), self.location_node,
                           _list_url('locations', site_id=obj.pk))
                + self._take(self.racks(site=obj, location__isnull=True), self.rack_node,
                             _list_url('racks', site_id=obj.pk))
            )
        if kind == 'location':
            return (
                self._take(self.locations(parent=obj), self.location_node, _list_url('locations', parent_id=obj.pk))
                + self._take(self.racks(location=obj), self.rack_node, _list_url('racks', location_id=obj.pk))
            )
        return []

