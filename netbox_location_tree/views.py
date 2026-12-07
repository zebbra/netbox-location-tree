from django.http import Http404
from django.shortcuts import get_object_or_404, render
from django.views import View

from dcim.models import Location, Region, Site, SiteGroup
from extras.models import Tag
from netbox.plugins import get_plugin_config
from netbox.views import generic
from utilities.views import ConditionalLoginRequiredMixin, ViewTab, register_model_view

from .tree import KINDS, NO_GROUP, NO_REGION, TreeBuilder


def selected_tag(request):
    """Tag slug from ?tag=, or the configured default when the parameter is absent. None if not visible."""
    slug = request.GET['tag'] if 'tag' in request.GET else get_plugin_config('netbox_location_tree', 'default_tag')
    if not slug:
        return None
    return Tag.objects.restrict(request.user, 'view').filter(slug=slug).values_list('slug', flat=True).first()


def builder(request):
    return TreeBuilder(
        request.user, get_plugin_config('netbox_location_tree', 'max_children'), tag=selected_tag(request),
        region_status_field=get_plugin_config('netbox_location_tree', 'region_status_field'),
    )


def tag_context(request, b):
    return {
        'selected_tag': b.tag,
        'all_tags': Tag.objects.restrict(request.user, 'view').order_by('name'),
    }


class TreeView(ConditionalLoginRequiredMixin, View):
    """The whole tree from the root regions (or root site groups)."""

    def get(self, request):
        by = 'group' if request.GET.get('by') == 'group' else 'region'
        b = builder(request)
        return render(request, 'netbox_location_tree/tree.html', {
            'by': by,
            'by_choices': (('region', 'By region'), ('group', 'By site group')),
            'nodes': b.roots(by),
            **tag_context(request, b),
        })


class ChildrenView(ConditionalLoginRequiredMixin, View):
    """htmx fragment with the child nodes of one node."""

    def get(self, request, kind, pk):
        if kind in (NO_REGION, NO_GROUP):
            obj = None
        elif kind in KINDS:
            obj = get_object_or_404(KINDS[kind].objects.restrict(request.user, 'view'), pk=pk)
        else:
            raise Http404
        return render(request, 'netbox_location_tree/children.html', {
            'nodes': builder(request).children(kind, obj),
        })


def _tab_view(model, kind):
    class TreeTabView(generic.ObjectView):
        queryset = model.objects.all()
        template_name = 'netbox_location_tree/tab.html'
        tab = ViewTab(label='Tree', weight=2000, permission='dcim.view_site')

        def get_extra_context(self, request, instance):
            b = builder(request)
            return {
                'root': b.node(kind, instance.pk),
                'nodes': b.children(kind, instance),
                **tag_context(request, b),
            }

    TreeTabView.__name__ = f'{model.__name__}TreeView'
    register_model_view(model, 'location_tree', path='tree')(TreeTabView)
    return TreeTabView


RegionTreeView = _tab_view(Region, 'region')
SiteGroupTreeView = _tab_view(SiteGroup, 'sitegroup')
SiteTreeView = _tab_view(Site, 'site')
LocationTreeView = _tab_view(Location, 'location')
