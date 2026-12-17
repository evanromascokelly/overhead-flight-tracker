"""config.example.py documents exactly the settings in eink/settings.py."""

import ast
import os
import runpy

from utilities.flight_common import zone_box

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _parse(name):
    with open(os.path.join(ROOT, name), encoding="utf-8") as f:
        return ast.parse(f.read(), filename=name)


def settings_keys():
    """Names read with _setting("NAME", default) in eink/settings.py."""
    keys = set()
    for node in ast.walk(_parse("eink/settings.py")):
        if (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
                and node.func.id == "_setting"):
            keys.add(node.args[0].value)
    return keys


def example_keys():
    """Upper-case names assigned at the top level of config.example.py."""
    keys = set()
    for node in _parse("config.example.py").body:
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name) and target.id.isupper():
                    keys.add(target.id)
    return keys


def test_settings_are_found():
    assert {"ZONE_HOME", "LOCATION_HOME", "EPD_VERSION", "BIRTHDAYS"} <= settings_keys()


def test_example_has_no_unknown_settings():
    assert example_keys() - settings_keys() == set()


def test_example_covers_every_setting():
    assert settings_keys() - example_keys() == set()


def test_setting_names_match_their_variables():
    for node in _parse("eink/settings.py").body:
        if isinstance(node, ast.Assign) and isinstance(node.value, ast.Call):
            call = node.value
            if isinstance(call.func, ast.Name) and call.func.id == "_setting":
                assert node.targets[0].id == call.args[0].value


def test_example_runs_and_uses_only_seattle():
    values = runpy.run_path(os.path.join(ROOT, "config.example.py"))
    assert values["WEATHER_LOCATION"] == "Seattle"
    lat, lon = values["LOCATION_HOME"][:2]
    zone = zone_box(values["ZONE_HOME"], values["LOCATION_HOME"])
    assert zone["br_y"] < lat < zone["tl_y"]
    assert zone["tl_x"] < lon < zone["br_x"]
