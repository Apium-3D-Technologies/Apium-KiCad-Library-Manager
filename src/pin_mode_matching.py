"""Offline, conservative pin mode recommendations, independent of Qt."""
from dataclasses import dataclass
import re

from .pin_mode_profiles import find_profile, pin_name

CATEGORIES = ("Resistor", "Diode", "Capacitor", "Inductor", "MOSFET", "Transistor",
              "LDO", "Voltage Regulator", "IC", "MC")


@dataclass(frozen=True)
class Recommendation:
    mode: str
    reason: str
    origin: str
    source: str = ""
    certain: bool = True


@dataclass(frozen=True)
class MatchResult:
    recommendations: tuple = ()
    automatic_mode: str = ""
    warning: str = ""
    source: str = ""


def result(modes, reason, origin="Name rule", source="", certain=True, warning=""):
    candidates = tuple(Recommendation(m, reason, origin, source, certain) for m in modes)
    return MatchResult(candidates, modes[0] if len(modes) == 1 and certain else "",
                       warning or (reason if not modes else ""), source)


SUPPLY = re.compile(r"^(?:VCC|VDD|AVCC|DVCC|AVDD|DVDD|VDDA|VDDIO|VCCIO|VCCA|VCCB|VBAT|GND|VSS|AGND|DGND|PGND|SGND|VSSA|VSSIO)\d*$")
VOLTAGE = re.compile(r"^[+-]?(?:\d+(?:[.,_]\d+)?V|\d+V\d+|\d+[.,]\d+)$")
GPIO = re.compile(r"^(?:P[A-K](?:[0-9]|1[0-5])|GPIO\d+|P\d+\.\d+)(?:[-/].+)?$")


def nc_family(name):
    compact = re.sub(r"[._/\s]", "", pin_name(name))
    if re.fullmatch(r"NC\d*", compact):
        return "NC"
    if re.fullmatch(r"(?:DNC|DONOTCONNECT)\d*", compact):
        return "DNC"
    if re.fullmatch(r"(?:DU|DNU|RESERVED|RSVD)\d*", compact):
        return "RESERVED"
    return ""


def component_kind(metadata, pins):
    """Reference letters alone cannot distinguish an IC from a connector or SCR."""
    description = metadata.get("Description", "").upper()
    ref = metadata.get("Reference", "").upper()
    mpn = metadata.get("MPN", "").upper()
    names = {pin_name(p.name) for p in pins}
    if any(word in description for word in ("CONNECTOR", "TERMINAL BLOCK", "HEADER", "USB TYPE-C")) or ref in ("J", "MOLEX", "USBC"):
        return "Connector"
    if "SCR" in description or "THYRISTOR" in description:
        return "SCR"
    if "MOSFET DRIVER" in description or "GATE DRIVER" in description:
        return "IC"
    if any(word in description for word in ("VOLTAGE REGULATOR", "DC DC CONVERTER", "DC-DC", "LOW DROP", "LDO")):
        return "Voltage Regulator"
    if ref == "R" or "RESISTOR" in description:
        return "Resistor"
    if ref == "C" or "CAPACITOR" in description:
        return "Capacitor"
    if ref == "L" or "INDUCTOR" in description or "CHOKE" in description or "FERRITE" in description:
        return "Inductor"
    if any(re.fullmatch(r"G(?:ATE)?\d*", n) for n in names) and any(re.fullmatch(r"D(?:RAIN)?\d*", n) for n in names) and any(re.fullmatch(r"S(?:OURCE)?\d*", n) for n in names):
        return "MOSFET"
    if names <= {"B", "BASE", "C", "COLLECTOR", "E", "EMITTER"} and len(names) >= 3:
        return "Transistor"
    if "MICROCONTROLLER" in description or mpn.startswith("STM32") or ref == "STM32_":
        return "MC"
    if "IDEAL DIODE" in description or "POWER DISTRIBUTION" in description or "LOAD DRIVER" in description:
        return "IC"
    if ref in ("D", "LED", "LED1") and len(pins) <= 3:
        return "Diode"
    if ref in ("IC", "U"):
        return "IC"
    return ""


def match_pins(snapshot, category):
    if category not in CATEGORIES:
        raise ValueError("Unknown matching category")
    profile, warning = find_profile(snapshot.metadata, snapshot.pins)
    kind = component_kind(snapshot.metadata, snapshot.pins)
    output = {}
    for pin in snapshot.pins:
        if profile:
            rule = profile.pins[pin.number]
            output[pin.identity] = result(rule.modes, rule.reason, "Datasheet profile", profile.source,
                                          rule.certain, warning)
            continue
        output[pin.identity] = match_name(pin.name, category, kind, warning)
    # Stacked leads share one electrical connection: retain one representative driver.
    stacks = {}
    for pin in snapshot.pins:
        stacks.setdefault((pin.unit, pin.body_style, pin.x, pin.y, pin.rotation), []).append(pin)
    for pins in stacks.values():
        powered = [p for p in pins if output[p.identity].automatic_mode in ("power_in", "power_out")]
        if len(powered) < 2 or len({output[p.identity].automatic_mode for p in powered}) != 1:
            continue
        primary = next((p for p in powered if not p.hidden), powered[0])
        for pin in powered:
            if pin is primary:
                continue
            output[pin.identity] = result(("passive",),
                "Stacked power pin: the representative pin carries the electrical type; this lead remains passive to avoid duplicate drivers or hidden global labels.",
                "Category rule", warning=output[pin.identity].warning)
    for pin in snapshot.pins:
        if pin.hidden and output[pin.identity].automatic_mode == "power_in":
            output[pin.identity] = result(("power_in",),
                "This hidden power input creates a global net label in KiCad; explicitly confirm that this behavior is intended.",
                certain=False, warning=output[pin.identity].warning)
    return output


def match_name(raw_name, category, kind="", warning=""):
    name = pin_name(raw_name)
    nc = nc_family(raw_name)
    if nc == "DNC":
        return result(("no_connect",), "DNC explicitly means do not connect; verify any conflicting datasheet instructions.", warning=warning)
    if nc == "NC":
        candidates = (Recommendation("free", "Only if the datasheet confirms an electrically unconnected package lead.", "Name rule", certain=False),
                      Recommendation("no_connect", "Only if the datasheet explicitly forbids connections to this lead.", "Name rule", certain=False))
        return MatchResult(candidates, "", warning)
    if nc:
        return MatchResult(warning=warning or "Reserved or do-not-use pin: the exact datasheet must specify its permitted connections.")
    if kind == "Connector":
        return result(("passive",), "A connector contact is passive, including contacts named VBUS or GND.", "Category rule", warning=warning)
    passive = ("Resistor", "Capacitor", "Inductor", "Diode")
    compatible = not kind or kind == category or (kind == "Voltage Regulator" and category == "LDO")
    if category in passive:
        if not compatible:
            return MatchResult(warning="Selected category conflicts with the component metadata; no automatic assignment was made.")
        return result(("passive",), "Terminal of a passive component or ordinary diode/LED.", "Category rule", warning=warning)
    if category in ("MOSFET", "Transistor"):
        if not compatible:
            return MatchResult(warning="Selected category conflicts with the component metadata; no automatic assignment was made.")
        controls = r"G(?:ATE)?\d*" if category == "MOSFET" else r"B(?:ASE)?\d*"
        terminals = r"(?:D(?:RAIN)?|S(?:OURCE)?)\d*" if category == "MOSFET" else r"(?:C(?:OLLECTOR)?|E(?:MITTER)?)\d*"
        if re.fullmatch(controls, name):
            return result(("input",), "Gate or base control terminal of a discrete transistor.", "Category rule", warning=warning)
        if re.fullmatch(terminals, name):
            return result(("passive",), "Current-carrying terminal of a discrete transistor.", "Category rule", warning=warning)
        return MatchResult(warning=warning or "Pin name is not recognized for the selected category.")
    # Known passive parts keep their nature even if the user starts with IC/MC.
    if kind in passive:
        return result(("passive",), "Terminal of a passive component or ordinary diode/LED.", "Category rule", warning=warning)
    if kind == "SCR":
        return MatchResult(warning="SCR pin: use the exact datasheet; BJT rules do not apply.")
    if SUPPLY.fullmatch(name):
        return result(("power_in",), "Dedicated supply or ground alias on an active component.", warning=warning)
    regulator = category in ("LDO", "Voltage Regulator") or kind == "Voltage Regulator"
    if regulator:
        if kind and kind not in ("Voltage Regulator", "IC"):
            return MatchResult(warning="Selected category conflicts with the component metadata; no automatic assignment was made.")
        if name in ("VIN", "+VIN", "-VIN", "IN", "INPUT", "IN+", "IN-"):
            return result(("power_in",), "Power input of a voltage regulator or converter.", "Category rule", warning=warning)
        if name in ("VOUT", "+VOUT", "-VOUT", "VO", "+VO", "-VO", "OUT", "OUTPUT", "OUT+", "OUT-"):
            return result(("power_out",), "Power output of a voltage regulator or converter.", "Category rule", warning=warning)
        if name in ("EN", "ENABLE", "CE", "FB", "ADJ", "SHDN"):
            return result(("input",), "Enable or documented feedback/adjust input of a regulator.", "Category rule", warning=warning)
    elif VOLTAGE.fullmatch(name):
        return result(("power_in",), "Explicit voltage rail alias on an IC or microcontroller.", warning=warning)
    if category == "MC" or kind == "MC":
        if GPIO.fullmatch(name):
            return result(("bidirectional",), "Configurable MCU GPIO; confirm dedicated or restricted alternate functions in the datasheet.", warning=warning)
    if name in ("VREF", "VREF+", "VREF-", "VCAP", "VREG", "BST", "BOOT", "EP") or name.startswith("VCAP"):
        return MatchResult(warning=warning or "Reference, bootstrap or special supply pin: its name alone does not establish its direction.")
    if re.fullmatch(r"(?:IRQ|INT|FAULT|PG|PGOOD)\d*", name):
        return MatchResult((
            Recommendation("output", "Only if the datasheet specifies a push-pull status or interrupt output.", "Name rule", certain=False),
            Recommendation("open_collector", "Only if the datasheet specifies an open-drain or open-collector signal output.", "Name rule", certain=False),
            Recommendation("input", "Only if this status or interrupt pin is an input on the exact device.", "Name rule", certain=False)), warning=warning)
    if re.fullmatch(r"\d*(?:TXD?|RXD?|SCLK|SCK|SCL|SDO|SDI|CS|OE|EN|ENABLE|RESET|NRST)\d*", name):
        return MatchResult((
            Recommendation("input", "Only if this signal is received by the exact device; interface names can describe the opposite endpoint.", "Name rule", certain=False),
            Recommendation("output", "Only if this signal is actively driven by the exact device without a high-impedance state.", "Name rule", certain=False),
            Recommendation("tri_state", "Only if the datasheet specifies an output that can enter a high-impedance state.", "Name rule", certain=False)), warning=warning)
    if name == "SDA":
        return result(("bidirectional",), "Only if SDA is a verified I2C data pin with both input and output capability.", certain=False, warning=warning)
    if "/" in name:
        return MatchResult(warning=warning or "Signal direction or drive structure depends on the exact device and operating mode.")
    return MatchResult(warning=warning or "No verified rule matches this pin; research or select its mode manually.")
