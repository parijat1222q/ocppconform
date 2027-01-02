"""Reference-station settings that are a device-model variable on a real station.

Most of the reference station's configuration is about the station the suite builds: how many
connectors it has, which profiles it speaks, whether it supports tariffs. Those are capabilities,
and a case that needs one either finds it or skips.

A few of them are different: the same fact is a writable variable on the station a maker brings.
TC_B_107_CS was the case that showed the difference. It set its priority list as a reference-station
setting, which on the suite's own station is applied before the station starts and on a real station
is never sent at all - so the case passed here while inheriting whatever list the previous case left
there. The rule that came out of it: a case that configures one of these must also declare the
variable, so the run sets it on whatever station it is pointed at.
"""

from __future__ import annotations

from dataclasses import replace

#: Reference-station setting -> the device-model variable that carries the same fact on a real
#: station. A case whose configure changes the setting must declare the variable too.
BOUNDARY_ATTRIBUTES: dict[str, tuple[str, str]] = {
    "network_profile_slots": ("OCPPCommCtrlr", "NetworkConfigurationPriority"),
}


def declared_variables(config) -> set[tuple[str, str]]:
    """The device-model variables a case's configured station carries."""
    return set(dict(getattr(config, "variables", {}) or {}))


def _sets_the_attribute(probe, base, attribute) -> bool:
    """Whether a case's configure sets this attribute itself, whatever value it picks.

    Probing with a value no case would ask for is what separates "the case set it" from "it happens
    to equal the default": TC_B_107_CS asked for the station's own default list, so a comparison
    with the default saw nothing while the case was still the one deciding it.
    """
    if probe is None:
        return False
    sentinel = _sentinel_for(getattr(base, attribute, None))
    try:
        probed = probe(replace(base, **{attribute: sentinel}))
    except Exception:  # noqa: BLE001 - a configure that cannot be probed is another test's finding
        return False
    return getattr(probed, attribute, None) != sentinel


def _declares_the_variable(probe, base, variable) -> bool:
    """Whether a case's configure writes this variable, rather than inheriting the default."""
    if probe is None:
        return False
    sentinel = "ocppconform-sentinel"
    variables = dict(getattr(base, "variables", {}) or {})
    variables[variable] = sentinel
    try:
        probed = probe(replace(base, variables=variables))
    except Exception:  # noqa: BLE001
        return False
    return dict(getattr(probed, "variables", {}) or {}).get(variable) != sentinel


def missing_declarations(case, base, configured) -> list[str]:
    """The variables a case should declare because it sets the matching setting.

    Empty means the case is consistent: either it sets no boundary setting, or it names the
    variable as well as the setting.
    """
    missing: list[str] = []
    probe = case.get("configure") if isinstance(case, dict) else getattr(case, "configure", None)
    for attribute, variable in BOUNDARY_ATTRIBUTES.items():
        sets_it = getattr(configured, attribute, None) != getattr(base, attribute, None) or _sets_the_attribute(
            probe, base, attribute
        )
        if not sets_it:
            continue
        declared = variable in declared_variables(configured) and _declares_the_variable(probe, base, variable)
        if not declared:
            missing.append(f"{attribute} changes but {variable[0]}.{variable[1]} is not declared")
    return missing


def _sentinel_for(value):
    """A value no case would ask for, so a configure that sets the attribute is visible."""
    if isinstance(value, tuple):
        return (97, 98, 99)
    if isinstance(value, bool):
        return not value
    if isinstance(value, int):
        return -97
    return "ocppconform-sentinel"
