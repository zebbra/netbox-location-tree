# Demo data: a region tree, site groups, a campus with buildings, floors and rooms, a site without region.
# Idempotent: rerunning keeps existing objects.
from django.contrib.contenttypes.models import ContentType
from extras.models import CustomField, CustomFieldChoiceSet, Tag
from dcim.models import Device, DeviceRole, DeviceType, Location, Manufacturer, Rack, Region, Site, SiteGroup


def get(model_cls, **kw):
    defaults = kw.pop('defaults', {})
    return model_cls.objects.get_or_create(**kw, defaults=defaults)[0]


def tree(model, name, parent=None, **extra):
    obj = model.objects.filter(name=name, **extra).first()
    if obj is None:
        slug = name.lower().replace(' ', '-').replace('.', '')
        if 'site' in extra:
            slug = f'{extra["site"].slug}-{slug}'
        obj = model(name=name, slug=slug, parent=parent, **extra)
        obj.save()
    return obj


ch = tree(Region, 'Schweiz')
bern = tree(Region, 'Bern', ch)
zh = tree(Region, 'Zuerich', ch)
tree(Region, 'Deutschland')  # empty region
campus_group = tree(SiteGroup, 'Campus')
dc_group = tree(SiteGroup, 'Rechenzentren')

campus = get(Site, name='Bern Campus', defaults={'slug': 'bern-campus', 'region': bern, 'group': campus_group})
thun = get(Site, name='Thun Aussenstelle', defaults={'slug': 'thun', 'region': bern, 'status': 'planned'})
dc = get(Site, name='RZ Zuerich West', defaults={'slug': 'rz-zuerich-west', 'region': zh, 'group': dc_group})
lab = get(Site, name='Labor', defaults={'slug': 'labor'})  # no region, no group

mf = get(Manufacturer, name='Generic', defaults={'slug': 'generic'})
sw_t = get(DeviceType, manufacturer=mf, model='Switch 48', defaults={'slug': 'switch-48'})
sw_role = get(DeviceRole, name='Switch', defaults={'slug': 'switch'})


def device(name, site, location=None, rack=None):
    return get(Device, name=name, defaults={
        'device_type': sw_t, 'role': sw_role, 'site': site, 'location': location, 'rack': rack})


# Bern Campus: 2 buildings x 3 floors x 4 rooms, one rack per room, one switch per rack
for b in ('Gebaeude A', 'Gebaeude B'):
    bldg = tree(Location, b, site=campus)
    for f in range(1, 4):
        floor = tree(Location, f'{b[-1]} {f}. OG', bldg, site=campus)
        for r in range(1, 5):
            room = tree(Location, f'{b[-1]} Raum {f}0{r}', floor, site=campus)
            rack = get(Rack, name=f'R-{b[-1]}{f}0{r}', site=campus, defaults={'location': room})
            device(f'sw-bern-{b[-1].lower()}{f}0{r}', campus, room, rack)
    device(f'ap-bern-{b[-1].lower()}', campus, bldg)
get(Rack, name='Bern Freiluft', site=campus, defaults={'status': 'reserved'})  # rack without location

# Thun: no locations, one rack directly on the site
thun_rack = get(Rack, name='T-01', site=thun)
device('sw-thun-01', thun, rack=thun_rack)
device('fw-thun-01', thun)

# RZ: hall with two rooms
hall = tree(Location, 'RZ Halle', site=dc)
for room_name in ('Serverraum 1', 'Serverraum 2'):
    room = tree(Location, room_name, hall, site=dc, status='active')
    for i in range(1, 4):
        rack = get(Rack, name=f'RZ-{room_name[-1]}-{i:02d}', site=dc, defaults={'location': room})
        device(f'srv-rz-{room_name[-1]}-{i:02d}', dc, room, rack)
tree(Location, 'Lager', site=dc, status='retired')

tree(Location, 'Werkstatt', site=lab)

# Tags for the "Count tag" selector
fixme = get(Tag, slug='fixme', defaults={'name': 'fixme', 'color': 'ff9800'})
get(Tag, slug='reviewed', defaults={'name': 'reviewed', 'color': '4caf50'})
for obj in (thun, Location.objects.get(name='A Raum 101'), Rack.objects.get(name='RZ-1-01'),
            Device.objects.get(name='sw-thun-01')):
    obj.tags.add(fixme)

# Tags as netbox-bossy-sync sets them
FIXME = {
    'fixme-verify': [Site.objects.get(name='RZ Zuerich West'), Location.objects.get(name='B 2. OG'),
                     Location.objects.get(name='B Raum 203'), Device.objects.get(name='sw-bern-b101')],
    'fixme-orphaned': [Rack.objects.get(name='Bern Freiluft'), Device.objects.get(name='fw-thun-01')],
    'fixme-name': [Location.objects.get(name='Lager'), Location.objects.get(name='A Raum 304')],
    'fixme-floor-conflict': [Location.objects.get(name='A 3. OG')],
    'fixme-no-region': [lab],
    'fixme-empty-room': [Location.objects.get(name='Werkstatt')],
    'fixme-duplicate': [Rack.objects.get(name='RZ-2-02')],
    'fixme-moved': [Device.objects.get(name='srv-rz-2-03')],
}
for slug, objs in FIXME.items():
    tag = get(Tag, slug=slug, defaults={'name': slug, 'color': 'ff5722'})
    for obj in objs:
        obj.tags.add(tag)

# Region custom field status, as in the BIT NetBox
STATUS = {'active': 'green', 'decommissioning': 'orange', 'planned': 'blue', 'retired': 'red', 'staging': 'cyan'}
cs = get(CustomFieldChoiceSet, name='Region Status', defaults={
    'extra_choices': [[v, v.capitalize()] for v in STATUS], 'choice_colors': STATUS})
cf = get(CustomField, name='status', defaults={'type': 'select', 'choice_set': cs})
cf.object_types.add(ContentType.objects.get_for_model(Region))
for name, status in (('Schweiz', 'active'), ('Bern', 'active'), ('Zuerich', 'planned'), ('Deutschland', 'retired')):
    r = Region.objects.get(name=name)
    if not r.custom_field_data.get('status'):
        r.custom_field_data['status'] = status
        r.save()

print('seeded')
