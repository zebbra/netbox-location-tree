# Load test data: one region with 30 sites x 1000 locations (10 buildings x 10 floors x 9 rooms + parents),
# one rack and one device per room, every 50th location and device tagged fixme-verify. Run after seed.py:
#   docker compose exec netbox sh -c '/opt/netbox/venv/bin/python /opt/netbox/netbox/manage.py shell < /demo/bulk.py'
from django.contrib.contenttypes.models import ContentType

from dcim.models import Device, DeviceRole, DeviceType, Location, Rack, Region, Site
from extras.models import Tag, TaggedItem


def tag_every(model, step, tag):
    ct = ContentType.objects.get_for_model(model)
    done = set(TaggedItem.objects.filter(content_type=ct, tag=tag).values_list('object_id', flat=True))
    ids = model.objects.filter(site__region__slug='bulk').order_by('pk').values_list('pk', flat=True)[::step]
    TaggedItem.objects.bulk_create([
        TaggedItem(content_type=ct, object_id=pk, tag=tag) for pk in ids if pk not in done
    ])


if Region.objects.filter(slug='bulk').exists():
    print('bulk data exists, only tagging')
    tag = Tag.objects.get(slug='fixme-verify')
    tag_every(Location, 50, tag)
    tag_every(Device, 50, tag)
    raise SystemExit

region = Region(name='Bulk', slug='bulk')
region.save()
dt = DeviceType.objects.get(slug='switch-48')
role = DeviceRole.objects.get(slug='switch')
mptt = {'tree_id': 0, 'lft': 0, 'rght': 0, 'level': 0}

for s in range(30):
    site = Site.objects.create(name=f'Bulk Site {s:02d}', slug=f'bulk-{s:02d}', region=region)
    locs = []
    for b in range(10):
        bldg = Location(name=f'B{b}', slug=f'b{b}', site=site, **mptt)
        locs.append(bldg)
        for f in range(10):
            floor = Location(name=f'B{b} F{f}', slug=f'b{b}-f{f}', site=site, parent=bldg, **mptt)
            locs.append(floor)
            for r in range(8):
                locs.append(Location(name=f'B{b} F{f} R{r}', slug=f'b{b}-f{f}-r{r}', site=site, parent=floor,
                                     **mptt))
    # bulk_create in parent order so parent ids exist
    for level in (lambda x: x.parent is None, lambda x: x.parent and x.parent.parent is None,
                  lambda x: x.parent and x.parent.parent is not None):
        batch = [x for x in locs if level(x)]
        for x in batch:
            x.parent_id = x.parent.pk if x.parent else None
        Location.objects.bulk_create(batch)
    rooms = [x for x in locs if x.parent and x.parent.parent is not None]
    racks = Rack.objects.bulk_create([Rack(name=f'{site.slug}-{x.slug}', site=site, location=x) for x in rooms])
    Device.objects.bulk_create([
        Device(name=f'dev-{r.name}', site=site, location=r.location, rack=r, device_type=dt, role=role)
        for r in racks
    ])
    print(site.name, len(locs), 'locations')

Location.objects.rebuild()
tag = Tag.objects.get(slug='fixme-verify')
tag_every(Location, 50, tag)
tag_every(Device, 50, tag)
print('bulk loaded', Location.objects.count(), 'locations')
