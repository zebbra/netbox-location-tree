# End-to-end checks against the seeded demo, run inside the NetBox container:
#   docker compose exec netbox sh -c '/opt/netbox/venv/bin/python /opt/netbox/netbox/manage.py shell < /demo/smoke.py'
# Runs in a transaction that is rolled back at the end.
from django.conf import settings
from django.contrib.auth import get_user_model
from django.db import connection, transaction
from django.test import Client
from django.test.utils import CaptureQueriesContext

from dcim.models import Location, Region, Site, SiteGroup
from netbox_location_tree.tree import TreeBuilder

settings.ALLOWED_HOSTS = [*settings.ALLOWED_HOSTS, 'testserver']  # Django test client host
User = get_user_model()


class Rollback(Exception):
    pass


failed = False


def check(cond, msg):
    global failed
    print(('ok   ' if cond else 'FAIL ') + msg)
    if not cond:
        failed = True


def summary(nodes):
    return {
        n.label: tuple(c.value if c else None for c in n.count_list) + (n.has_children,)
        for n in nodes if not n.more
    }


def expect(name, nodes, expected):
    got = summary(nodes)
    check(got == expected, name + ('' if got == expected else f': {got}'))
    if got != expected:
        print('     expected', expected)


try:
    with transaction.atomic():
        exec(open('/demo/seed.py').read(), {})
        admin = User.objects.get(username='admin')
        b = TreeBuilder(admin)

        roots = [n for n in b.roots() if not n.label.startswith('Bulk')]
        expect('roots by region', roots, {
            'Deutschland': (0, 0, 0, 0, False),
            'Schweiz': (3, 36, 32, 34, True),
            'Sites without region': (1, 1, 0, 0, True),
        })
        bulk = Region.objects.filter(slug='bulk').exists()  # bulk.py sites have no group
        expect('roots by group', [n for n in b.roots('group') if not (bulk and n.kind == 'nogroup')], {
            'Campus': (1, 32, 25, 26, True),
            'Rechenzentren': (1, 4, 6, 6, True),
            **({} if bulk else {'Sites without group': (2, 1, 1, 2, True)}),
        })
        expect('Schweiz', b.children('region', Region.objects.get(name='Schweiz')), {
            'Bern': (2, 32, 26, 28, True),
            'Zuerich': (1, 4, 6, 6, True),
        })
        expect('Bern', b.children('region', Region.objects.get(name='Bern')), {
            'Bern Campus': (None, 32, 25, 26, True),
            'Thun Aussenstelle': (None, 0, 1, 2, True),
        })
        expect('no region', b.children('noregion'), {'Labor': (None, 1, 0, 0, True)})
        campus = Site.objects.get(name='Bern Campus')
        expect('Bern Campus', b.children('site', campus), {
            'Gebaeude A': (None, 15, 12, 13, True),
            'Gebaeude B': (None, 15, 12, 13, True),
            'Bern Freiluft': (None, None, None, 0, False),
        })
        expect('Gebaeude A', b.children('location', Location.objects.get(name='Gebaeude A')), {
            'A 1. OG': (None, 4, 4, 4, True),
            'A 2. OG': (None, 4, 4, 4, True),
            'A 3. OG': (None, 4, 4, 4, True),
        })
        expect('A Raum 101', b.children('location', Location.objects.get(name='A Raum 101')), {
            'R-A101': (None, None, None, 1, False),
        })
        check(b.node('site', campus.pk).status == 'Active', 'site node has status')

        # Fixed query count per expand, independent of the number of children
        floor = Location.objects.get(name='A 1. OG')
        with CaptureQueriesContext(connection) as q1:
            b.children('location', floor)
        with CaptureQueriesContext(connection) as q2:
            b.children('site', campus)
        check(len(q1) == 2 and len(q2) == 2, f'two queries per expand ({len(q1)}, {len(q2)})')

        small = TreeBuilder(admin, max_children=2)
        nodes = small.children('location', Location.objects.get(name='A 1. OG'))
        check([n.more for n in nodes] == [0, 0, 2], f'max_children cuts and adds "2 more" ({[n.more for n in nodes]})')

        # HTTP
        c = Client()
        c.force_login(admin)
        r = c.get('/plugins/location-tree/')
        html = r.content.decode()
        check(r.status_code == 200 and 'Schweiz' in html and 'Sites without region' in html
              and 'hx-trigger="toggle once"' in html, f'tree page (status {r.status_code})')
        r = c.get('/plugins/location-tree/?by=group')
        check(r.status_code == 200 and 'Rechenzentren' in r.content.decode(), f'tree page by group ({r.status_code})')
        r = c.get(f'/plugins/location-tree/children/site/{campus.pk}/')
        html = r.content.decode()
        check(r.status_code == 200 and 'Gebaeude A' in html and f'/dcim/racks/?location_id=' in html,
              f'children fragment (status {r.status_code})')
        r = c.get('/plugins/location-tree/children/noregion/0/')
        check(r.status_code == 200 and 'Labor' in r.content.decode(), f'no-region fragment ({r.status_code})')
        r = c.get('/plugins/location-tree/children/bogus/1/')
        check(r.status_code == 404, f'unknown kind 404 ({r.status_code})')
        for obj in (Region.objects.get(name='Bern'), SiteGroup.objects.get(name='Campus'), campus,
                    Location.objects.get(name='Gebaeude A')):
            r = c.get(obj.get_absolute_url() + 'tree/')
            html = r.content.decode()
            check(r.status_code == 200 and 'lt-tree' in html and str(obj.name) in html,
                  f'tree tab on {obj._meta.model_name} (status {r.status_code})')
        i = html.find('href="/plugins/location-tree/"')
        check(html.count('href="/plugins/location-tree/"') == 1
              and html.find('href="/dcim/locations/"') < i < html.find('href="/tenancy/tenants/"'),
              'menu entry once, under Organization › Sites after Locations')
        r = c.get(campus.get_absolute_url())
        check('/tree/' in r.content.decode(), 'site page shows the Tree tab')

        # A user without permissions sees nothing
        viewer = User.objects.create_user('viewer', password='x')
        c2 = Client()
        c2.force_login(viewer)
        r = c2.get(f'/plugins/location-tree/children/site/{campus.pk}/')
        check(r.status_code == 404, f'children hidden without permission ({r.status_code})')
        check(TreeBuilder(viewer).roots() == [], 'no roots without permission')

        raise Rollback
except Rollback:
    pass

print('SMOKE FAILED' if failed else 'SMOKE OK')
