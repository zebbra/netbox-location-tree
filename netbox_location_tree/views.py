from django.http import Http404
from django.shortcuts import get_object_or_404, render
from django.views import View

from dcim.models import Location, Region, Site, SiteGroup
from netbox.plugins import get_plugin_config
from netbox.views import generic
from utilities.views import ConditionalLoginRequiredMixin, ViewTab, register_model_view

from .tree import KINDS, NO_GROUP, NO_REGION, TreeBuilder


def builder(request):
    return TreeBuilder(request.user, get_plugin_config('netbox_location_tree', 'max_children'))


class TreeView(ConditionalLoginRequiredMixin, View):
    """The whole tree from the root regions (or root site groups)."""

    def get(self, request):
        by = 'group' if request.GET.get('by') == 'group' else 'region'
        return render(request, 'netbox_location_tree/tree.html', {
            'by': by,
            'nodes': builder(request).roots(by),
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
            }

    TreeTabView.__name__ = f'{model.__name__}TreeView'
    register_model_view(model, 'location_tree', path='tree')(TreeTabView)
    return TreeTabView


RegionTreeView = _tab_view(Region, 'region')
SiteGroupTreeView = _tab_view(SiteGroup, 'sitegroup')
SiteTreeView = _tab_view(Site, 'site')
LocationTreeView = _tab_view(Location, 'location')
