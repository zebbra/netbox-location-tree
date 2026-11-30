"""Tree nodes for the site hierarchy.

One call to get_children() returns all child nodes of one node, counts included. The counts are correlated
subqueries on the child querysets, so an expand costs a fixed number of queries no matter how many
children it has. Subtrees of regions, site groups and locations use the MPTT columns (tree_id, lft, rght).
"""
from dataclasses import dataclass, field
from urllib.parse import urlencode

from django.db.models import F, Func, IntegerField, OuterRef, Subquery
from django.urls import reverse

from dcim.models import Device, Location, Rack, Region, Site, SiteGroup

COUNT_KEYS = ('sites', 'locations', 'racks', 'devices')
LIST_VIEWS = {
    'sites': 'dcim:site_list',
    'locations': 'dcim:location_list',
    'racks': 'dcim:rack_list',
    'devices': 'dcim:device_list',
}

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

    @property
    def count_list(self):
        return [self.counts.get(k) for k in COUNT_KEYS]

    @property
    def children_url(self):
        return reverse('plugins:netbox_location_tree:children', kwargs={'kind': self.kind, 'pk': self.pk})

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


class TreeBuilder:
    def __init__(self, user, max_children=500):
        self.user = user
        self.max_children = max_children

    def qs(self, model):
        return model.objects.restrict(self.user, 'view')

    # Annotated child querysets per kind

    def regions(self, **filters):
        sub = _subtree('region__')
        site_sub = _subtree('site__region__')
        return self.qs(Region).filter(**filters).annotate(
            n_sites=_count(self.qs(Site), **sub),
            n_locations=_count(self.qs(Location), **site_sub),
            n_racks=_count(self.qs(Rack), **site_sub),
            n_devices=_count(self.qs(Device), **site_sub),
        ).order_by('name')

    def sitegroups(self, **filters):
        sub = _subtree('group__')
        site_sub = _subtree('site__group__')
        return self.qs(SiteGroup).filter(**filters).annotate(
            n_sites=_count(self.qs(Site), **sub),
            n_locations=_count(self.qs(Location), **site_sub),
            n_racks=_count(self.qs(Rack), **site_sub),
            n_devices=_count(self.qs(Device), **site_sub),
        ).order_by('name')

    def sites(self, **filters):
        site = {'site': OuterRef('pk')}
        return self.qs(Site).filter(**filters).annotate(
            n_locations=_count(self.qs(Location), **site),
            n_racks=_count(self.qs(Rack), **site),
            n_devices=_count(self.qs(Device), **site),
        ).order_by('name')

    def locations(self, **filters):
        loc_sub = _subtree('location__')
        return self.qs(Location).filter(**filters).annotate(
            n_locations=_count(
                self.qs(Location), tree_id=OuterRef('tree_id'), lft__gt=OuterRef('lft'), lft__lt=OuterRef('rght'),
            ),
            n_racks=_count(self.qs(Rack), **loc_sub),
            n_devices=_count(self.qs(Device), **loc_sub),
        ).order_by('name')

    def racks(self, **filters):
        return self.qs(Rack).filter(**filters).annotate(
            n_devices=_count(self.qs(Device), rack=OuterRef('pk')),
        ).order_by('name')

    # Nodes

    def _counts(self, obj, keys, **params):
        return {k: Count(getattr(obj, f'n_{k}'), _list_url(k, **params)) for k in keys}

    def region_node(self, r):
        return Node(
            'region', r.pk, r.name, r.get_absolute_url(),
            counts=self._counts(r, COUNT_KEYS, region_id=r.pk),
            has_children=r.rght - r.lft > 1 or r.n_sites > 0,
        )

    def sitegroup_node(self, g):
        return Node(
            'sitegroup', g.pk, g.name, g.get_absolute_url(),
            counts=self._counts(g, COUNT_KEYS, site_group_id=g.pk),
            has_children=g.rght - g.lft > 1 or g.n_sites > 0,
        )

    def site_node(self, s):
        return Node(
            'site', s.pk, s.name, s.get_absolute_url(), s.get_status_display(), s.get_status_color(),
            counts=self._counts(s, COUNT_KEYS[1:], site_id=s.pk),
            has_children=s.n_locations > 0 or s.n_racks > 0,
        )

    def location_node(self, loc):
        counts = self._counts(loc, COUNT_KEYS[1:], location_id=loc.pk)
        counts['locations'].url = _list_url('locations', ancestor_id=loc.pk)
        return Node(
            'location', loc.pk, loc.name, loc.get_absolute_url(), loc.get_status_display(), loc.get_status_color(),
            counts=counts,
            has_children=loc.n_locations > 0 or loc.n_racks > 0,
        )

    def rack_node(self, rack):
        return Node(
            'rack', rack.pk, rack.name, rack.get_absolute_url(), rack.get_status_display(), rack.get_status_color(),
            counts=self._counts(rack, ('devices',), rack_id=rack.pk),
        )

    def _no_parent_node(self, kind, label, filter_key, param):
        qs = self.qs(Site).filter(**{f'{filter_key}__isnull': True})
        if not qs.exists():
            return None
        n_sites = qs.count()
        return Node(
            kind, 0, label,
            counts={
                'sites': Count(n_sites, _list_url('sites', **{param: 'null'})),
                'locations': Count(self.qs(Location).filter(**{f'site__{filter_key}__isnull': True}).count(),
                                   _list_url('locations', **{param: 'null'})),
                'racks': Count(self.qs(Rack).filter(**{f'site__{filter_key}__isnull': True}).count(),
                               _list_url('racks', **{param: 'null'})),
                'devices': Count(self.qs(Device).filter(**{f'site__{filter_key}__isnull': True}).count(),
                                 _list_url('devices', **{param: 'null'})),
            },
            has_children=True,
        )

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
        qs = {
            'region': self.regions, 'sitegroup': self.sitegroups, 'site': self.sites,
            'location': self.locations, 'rack': self.racks,
        }[kind](pk=pk)
        obj = qs.first()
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

