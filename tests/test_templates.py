from pathlib import Path

TEMPLATES = Path(__file__).parent.parent / 'netbox_location_tree' / 'templates' / 'netbox_location_tree'


def test_lazy_load_on_first_toggle():
    node = (TEMPLATES / '_node.html').read_text()
    assert 'hx-trigger="toggle once"' in node
    assert 'hx-get="{{ node.children_url }}"' in node


def test_templates_packaged():
    pyproject = (Path(__file__).parent.parent / 'pyproject.toml').read_text()
    assert 'templates/**/*.html' in pyproject
