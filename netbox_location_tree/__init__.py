from netbox.plugins import PluginConfig

__version__ = '0.1.0'


class LocationTreeConfig(PluginConfig):
    name = 'netbox_location_tree'
    verbose_name = 'Location Tree'
    description = 'Collapsible tree of regions, site groups, sites, locations and racks'
    version = __version__
    author = 'Stefan Grosser'
    base_url = 'location-tree'
    min_version = '4.6.5'
    default_settings = {
        # Children rendered per group (sub-nodes, sites, racks) on one expand; the rest link to the list view
        'max_children': 500,
        # Menu entry under Organization › Sites; False puts it in the Plugins menu
        'organization_menu': True,
        # Tag slug counted in the "Tagged" column when the page has no ?tag= selection
        'default_tag': None,
    }

    def ready(self):
        super().ready()
        from . import views  # noqa: F401  registers the tabs


config = LocationTreeConfig
