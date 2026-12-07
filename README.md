# netbox-location-tree

NetBox plugin that shows the site hierarchy as a collapsible tree: regions › sub-regions › sites ›
locations (buildings › floors › rooms) › racks. Every node shows its status and how many sites,
locations, racks and devices lie below it, each count linking to the filtered NetBox list.

<img src="docs/tree-page.png" alt="Tree page: regions down to rooms, with counts and the fixme-verify tag counted per subtree" width="760">

Status: **early version (0.1)**. Read-only, it creates no models and no migrations.

## Why

Regions, site groups and locations nest in NetBox, but the core UI shows them only as indented flat
tables, one model at a time. There is no view that goes from a region down to the racks of a room,
and no quick way to see where the racks and devices of a region actually are. No existing plugin
covers this; the closest, netbox-folderview, does a tree for IP prefixes only.

## What it does

- A **Tree** tab on region, site group, site and location pages. The tree starts at the object and
  shows everything below it.
- A **Tree** page (Organization › Sites › Tree) with the whole tree from the root regions, plus *Sites
  without region*. A toggle switches to site groups as the top levels. The menu entry sits under
  *Organization › Sites*, after *Locations*. NetBox has no API for that, so the plugin appends it to
  the core menu at startup; if the core menu layout changes, it falls back to the Plugins menu.
- Per node: link, status badge (sites, locations, racks; regions from the
  custom field `status`, label and color from its choice set), counts of sites / locations / racks /
  devices in the subtree. A count links to the NetBox list filtered to exactly those objects.
- **Count tag**: pick one tag (e.g. `fixme`) and every node gets a *Tagged* column with the number
  of sites, locations, racks and devices carrying it in its subtree, the node itself included
  (breakdown on hover). Nodes that carry the tag themselves show it as a badge. So a problem spot
  is visible from the top region down. The choice is in the URL (`?tag=fixme`), links can be shared.
  <img src="docs/tree-tab.png" alt="Tree tab on a site, counting the fixme-name tag" width="620">

- Racks are the leaves; devices appear as counts only, linking to the device list.
- Children load only when a node is opened (`<details>` + htmx, which NetBox already ships).

It is built for large installations (tested with ~30k locations): one expand costs one query per
child type (e.g. locations and racks of a site), the counts are correlated subqueries using the MPTT
columns of regions, site groups and locations. Long child lists are cut at `max_children` with a
"N more…" link to the list view. Counts and children respect the user's object permissions.

## Install

```
pip install git+https://github.com/zebbra/netbox-location-tree.git
```

```python
PLUGINS = ["netbox_location_tree"]
PLUGINS_CONFIG = {
    "netbox_location_tree": {
        "max_children": 500,  # children per group rendered on one expand
        "organization_menu": True,  # False: entry in the Plugins menu instead of Organization › Sites
        "default_tag": None,  # tag slug preselected in "Count tag"
        "region_status_field": "status",  # region custom field shown as status badge, colors from its choice set
    },
}
```

No migrations, no static files to collect. Requires NetBox 4.6.5 or later.

## Development

`dev/` has a demo stack with NetBox, the plugin from this checkout and seed data:

```
cd dev
docker compose up -d        # http://localhost:8013  (admin / admin), seeds on first start
docker compose exec netbox sh -c '/opt/netbox/venv/bin/python /opt/netbox/netbox/manage.py shell < /demo/smoke.py'
docker compose exec netbox sh -c '/opt/netbox/venv/bin/python /opt/netbox/netbox/manage.py shell < /demo/bulk.py'  # ~27k locations
pytest tests
```

After code changes: `docker compose up -d --force-recreate netbox`.

## Ideas

- Devices without a rack as leaves below locations.
