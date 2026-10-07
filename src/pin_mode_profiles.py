"""Curated datasheet profiles. Exact identity and the complete pinout are checked."""
from dataclasses import dataclass
import re


def normalized(value):
    return re.sub(r"[^A-Z0-9]", "", value.upper())


def pin_name(value):
    value = re.sub(r"~\{([^{}]*)\}", r"\1", value.strip().upper()).replace("−", "-")
    return value.strip("#~").replace("_", "").replace(" ", "")


def package_name(value):
    value = re.sub(r"\([^)]*\)|\[[^]]*\]", "", value.upper())
    value = re.sub(r"[-,]\d+(?:\.\d+)?MIL.*$", "", value)
    return normalized(value)


@dataclass(frozen=True)
class ProfileRule:
    names: tuple
    modes: tuple
    reason: str = "Verified pin function for this exact part and package."
    certain: bool = True


@dataclass(frozen=True)
class PartProfile:
    mpns: tuple
    manufacturers: tuple
    packages: tuple
    pins: dict
    source: str


def layout(names, assignments):
    """Every package lead must be accounted for, including unresolved leads."""
    result = {str(i): ProfileRule(tuple(name.split("|")), (),
              "Special pin: verify its electrical function before selecting a mode.", False)
              for i, name in enumerate(names.split(), 1)}
    for mode, numbers in assignments.items():
        for number in numbers.split():
            rule = result[number]
            result[number] = ProfileRule(rule.names, (mode,), FUNCTION_REASONS[mode])
    return result


def special(pins, number, modes, reason, certain=False):
    pins[number] = ProfileRule(pins[number].names, tuple(modes), reason, certain)
    return pins


PROFILES = []
FUNCTION_REASONS = {
    "input": "Documented control, data or measurement input on this exact part and package.",
    "output": "Documented actively driven signal or reference output on this exact part and package.",
    "bidirectional": "Documented interface pin with both receive and drive capability.",
    "tri_state": "Documented signal output that can enter a high-impedance state.",
    "power_in": "Documented supply or ground connection of this exact part and package.",
    "power_out": "Documented power-delivery output of this exact part and package.",
    "free": "The datasheet confirms this package lead is electrically unconnected.",
    "no_connect": "The datasheet explicitly forbids connections to this package lead.",
    "open_collector": "Documented open-drain or open-collector output; use an appropriate pull-up.",
    "passive": "Documented common output lead; connect it with the representative power-output lead.",
}


def register(mpns, manufacturers, packages, names, assignments, source, specials=()):
    pins = layout(names, assignments)
    for number, modes, reason, certain in specials:
        special(pins, number, modes, reason, certain)
    PROFILES.append(PartProfile(tuple(mpns), tuple(manufacturers), tuple(packages), pins, source))


TI = ("TI", "Texas Instruments")
ST = ("ST", "STMicroelectronics")
ADI = ("ADI", "Analog Devices", "MAXIM", "Maxim Integrated")
MC = ("MICROCHIP", "Microchip Technology")

register(("ADUM1411ARWZ-RL",), ADI, ("SOIC16",),
         "VDD1 GND1 VIA VIB VIC VOD CTRL1 GND1 GND2 CTRL2 VID VOC VOB VOA GND2 VDD2",
         {"power_in": "1 2 8 9 15 16", "input": "3 4 5 7 10 11", "output": "6 12 13 14"},
         "https://www.analog.com/media/en/technical-documentation/data-sheets/ADuM1410_1411_1412.pdf")
register(("24LC04BT-E/OT",), MC, ("SOT235",), "SCL VSS SDA VCC WP",
         {"input": "1 5", "power_in": "2 4", "bidirectional": "3"},
         "https://ww1.microchip.com/downloads/aemDocuments/documents/MPD/ProductDocuments/DataSheets/24AA04-24LC04B-24FC04-4K-I2C-Serial-EEPROM-DS20001708.pdf")
register(("M24M01-RMN6TP",), ST, ("SOIC8", "SO8"), "DU E1 E2 VSS SDA SCL WC# VCC",
         {"input": "2 3 6 7", "power_in": "4 8", "bidirectional": "5"},
         "https://www.st.com/resource/en/datasheet/m24m01-r.pdf",
         (("1", ("passive", "no_connect"),
           "DU may be left floating or tied to VSS only; choose passive for that restricted connection, or no_connect to forbid connections in this symbol.", False),))
register(("M95640-DRDW8TP/K",), ST, ("TSSOP8",), "S# Q W# VSS D C HOLD# VCC",
         {"input": "1 3 5 6 7", "power_in": "4 8", "tri_state": "2"},
         "https://www.st.com/resource/en/datasheet/m95640-dre.pdf")
register(("SN65HVD230DR",), TI, ("SOIC8",), "D GND VCC R VREF CANL CANH RS",
         {"input": "1 8", "power_in": "2 3", "output": "4 5", "bidirectional": "6 7"},
         "https://www.ti.com/lit/ds/symlink/sn65hvd230.pdf")
register(("SN74AHC1G08DBVR",), TI, ("SOT235",), "A B GND Y VCC",
         {"input": "1 2", "output": "4", "power_in": "3 5"},
         "https://www.ti.com/lit/ds/symlink/sn74ahc1g08.pdf")
register(("SN74HCT125DR",), TI, ("SOIC14",),
         "1OE# 1A 1Y 2OE# 2A 2Y GND 3Y 3A 3OE# 4Y 4A 4OE# VCC",
         {"input": "1 2 4 5 9 10 12 13", "tri_state": "3 6 8 11", "power_in": "7 14"},
         "https://www.ti.com/lit/ds/symlink/sn74hct125.pdf")
register(("SN74LVC2G125DCUR",), TI, ("VSSOP8",), "1OE# 1A 2Y GND 2A 1Y 2OE# VCC",
         {"input": "1 2 5 7", "tri_state": "3 6", "power_in": "4 8"},
         "https://www.ti.com/lit/ds/symlink/sn74lvc2g125.pdf")
register(("TXS0104EDR",), TI, ("SOIC14",), "VCCA A1 A2 A3 A4 NC GND OE NC B4 B3 B2 B1 VCCB",
         {"power_in": "1 7 14", "bidirectional": "2 3 4 5 10 11 12 13", "input": "8", "free": "6 9"},
         "https://www.ti.com/lit/ds/symlink/txs0104e.pdf")
for mpns, source in [(("TC4427AEOA713",), "https://ww1.microchip.com/downloads/aemDocuments/documents/APID/ProductDocuments/DataSheets/TC4426A-TC4427A-TC4428A-1.5A-Dual-High-Speed-Power-MOSFET-Drivers-20001423.pdf"),
                     (("TC4427EOA",), "https://ww1.microchip.com/downloads/en/DeviceDoc/20001422g.pdf"),
                     (("MCP1404-E/SN",), "https://ww1.microchip.com/downloads/en/DeviceDoc/22022b.pdf")]:
    register(mpns, MC, ("SOIC8",), "NC INA GND INB OUTB|OUTB# VDD OUTA|OUTA# NC",
             {"input": "2 4", "output": "5 7", "power_in": "3 6"}, source)
register(("MAX31856MUD+",), ADI, ("TSSOP14",),
         "AGND BIAS T- T+ AVDD DNC DRDY# DVDD CS# SCK SDO SDI FAULT# DGND",
         {"power_in": "1 5 8 14", "output": "2 7 13", "input": "3 4 9 10 12", "tri_state": "11", "no_connect": "6"},
         "https://www.analog.com/media/en/technical-documentation/data-sheets/MAX31856.pdf")
register(("MAX31865ATP+T",), ADI, ("QFN20EP", "TQFN20EP"),
         "BIAS REFIN+ REFIN- ISENSOR FORCE+ FORCE2 RTDIN+ RTDIN- FORCE- GND2 SDI SCLK #CS SDO DGND GND1 N.C|N.C.|NC #DRDY DVDD VDD EP",
         {"power_in": "10 15 16 19 20 21", "output": "1 18", "input": "2 3 6 7 8 11 12 13", "tri_state": "14", "no_connect": "17"},
         "https://www.analog.com/media/en/technical-documentation/data-sheets/MAX31865.pdf")
register(("SPX5205M5-L-5-0/TR",), ("MaxLinear",), ("SOT235",), "IN GND EN BYP/ADJ|BYP OUT",
         {"power_in": "1 2", "input": "3", "power_out": "5"}, "https://www.maxlinear.com/ds/spx5205.pdf",
         (("4", ("output",), "This fixed 5 V variant exposes its internal reference at BYP for an optional bypass capacitor; it is not ADJ.", True),))
register(("TLV75533PDBVR",), TI, ("SOT235",), "IN GND EN NC OUT",
         {"power_in": "1 2", "input": "3", "free": "4", "power_out": "5"},
         "https://e2e.ti.com/support/power-management-group/power-management/f/power-management-forum/1266481/tlv755p-nc-pin-of-dbv-package")
register(("LMS8117AMP-3.3/NOPB",), TI, ("SOT223",), "GND OUTPUT INPUT OUTPUT",
         {"power_in": "1 3", "power_out": "2", "passive": "4"},
         "https://www.ti.com/lit/ds/symlink/lms8117a.pdf",
         (("4", ("passive",), "The tab and output lead are internally common; connect both to the same output net.", True),))
register(("AP63205WU-7",), ("DIODES", "Diodes Incorporated"), ("TSOT236",), "FB EN VIN GND SW BST",
         {"input": "1 2", "power_in": "3 4", "power_out": "5"},
         "https://www.diodes.com/datasheet/download/AP63200-AP63201-AP63203-AP63205.pdf",
         (("6", (), "BST is the floating high-side bootstrap supply; verify the appropriate electrical type and its capacitor to SW.", False),))
register(("LM66100DCKR",), TI, ("SC706",), "VIN GND CE# NC|N/C ST VOUT",
         {"power_in": "1 2", "input": "3", "free": "4", "open_collector": "5", "power_out": "6"},
         "https://www.ti.com/lit/ds/symlink/lm66100.pdf")
register(("LM73100RPWR",), TI, ("VQFN10HR",), "EN/UVLO OVLO PG PGTH IN OUT DVDT|DV/DT GND IMON DNC",
         {"input": "1 2 4", "open_collector": "3", "power_in": "5 8", "power_out": "6", "output": "7 9", "no_connect": "10"},
         "https://www.ti.com/lit/ds/symlink/lm7310.pdf")
register(("BTS5030-1EJA",), ("Infineon",), ("DSO8EP",), "GND IN DEN IS NC OUT OUT OUT VS|VSS",
         {"power_in": "1 9", "input": "2 3", "output": "4", "free": "5", "power_out": "6", "passive": "7 8"},
         "https://www.infineon.com/dgdl/Infineon-BTS5030-1EJA-DS-v02_20-EN.pdf?fileId=5546d46259d9a4bf015a84f3e686758a",
         (("7", ("passive",), "OUT pins 6, 7 and 8 are internally common and must all be connected on the PCB; pin 6 represents the power source.", True),
          ("8", ("passive",), "OUT pins 6, 7 and 8 are internally common and must all be connected on the PCB; pin 6 represents the power source.", True),
          ("9", ("power_in",), "The datasheet calls this supply tab VS, not VSS; verify the symbol label. Its function is battery supply.", True)))
register(("HLW8112",), ("Hiliwei Tech", "Hiliwi"), ("SSOP16",),
         "IAP IAN IBP IBN VP GND VREF|REF SDO/TX SDI/RX SCLK SCSN SPIEN CLKI CLKO/INT1 INT2 VDD",
         {"input": "1 2 3 4 5 9 10 11 12 13", "output": "8 14 15", "power_in": "6 16"},
         "https://datasheet.lcsc.com/datasheet/pdf/7618fcc29341bc35e74ce1d001211dc8.pdf?productCode=C970140",
         (("7", (), "The reference pin has conflicting input/reference-source descriptions; verify its function before selecting a mode.", False),))
register(("SY6280AAAC",), ("Silergy", "Silergy Corp"), ("SOT235",), "OUT GND ISET EN IN",
         {"power_out": "1", "power_in": "2 5", "input": "4"},
         "https://www.silergy.com/zh/download/downloadFile?ftype=note&id=4369&type=product",
         (("3", (), "ISET programs the current limit through a resistor to ground; its electrical drive/sense behavior needs verification.", False),))

STM64 = "VBAT PC13 PC14-OSC32_IN PC15-OSC32_OUT PF0-OSC_IN PF1-OSC_OUT PG10-NRST PC0 PC1 PC2 PC3 PA0 PA1 PA2 VSS VDD PA3 PA4 PA5 PA6 PA7 PC4 PC5 PB0 PB1 PB2 VSSA VREF+ VDDA PB10 VSS VDD PB11 PB12 PB13 PB14 PB15 PC6 PC7 PC8 PC9 PA8 PA9 PA10 PA11 PA12 VSS VDD PA13 PA14 PA15 PC10 PC11 PC12 PD2 PB3 PB4 PB5 PB6 PB7 PB8-BOOT0 PB9 VSS VDD"
STM100 = "PE2 PE3 PE4 PE5 PE6 VBAT PC13 PC14-OSC32_IN PC15-OSC32_OUT PF9 PF10 PF0-OSC_IN PF1-OSC_OUT PG10-NRST PC0 PC1 PC2 PC3 PF2 PA0 PA1 PA2 VSS VDD PA3 PA4 PA5 PA6 PA7 PC4 PC5 PB0 PB1 PB2 VSSA VREF+ VDDA PE7 PE8 PE9 PE10 PE11 PE12 PE13 PE14 PE15 PB10 VSS VDD PB11 PB12 PB13 PB14 PB15 PD8 PD9 PD10 PD11 PD12 PD13 PD14 PD15 VSS VDD PC6 PC7 PC8 PC9 PA8 PA9 PA10 PA11 PA12 VSS VDD PA13 PA14 PA15 PC10 PC11 PC12 PD0 PD1 PD2 PD3 PD4 PD5 PD6 PD7 PB3 PB4 PB5 PB6 PB7 PB8-BOOT0 PB9 PE0 PE1 VSS VDD"
for mpn, names, package, source in [
    ("STM32G431RBT6", STM64, "LQFP64", "https://www.st.com/resource/en/datasheet/stm32g431rb.pdf"),
    ("STM32G474RET6", STM64, "LQFP64", "https://www.st.com/resource/en/datasheet/stm32g474re.pdf"),
    ("STM32G474VET6", STM100, "LQFP100", "https://www.st.com/resource/en/datasheet/stm32g474re.pdf"),
]:
    pins = layout(names, {})
    for number, rule in list(pins.items()):
        name = rule.names[0]
        if name == "VREF+":
            special(pins, number, ("input", "output"),
                    "Choose input for an external ADC/DAC reference, or output when the internal reference buffer is enabled.")
        elif name in ("VBAT", "VSS", "VDD", "VSSA", "VDDA"):
            special(pins, number, ("power_in",), "Dedicated MCU supply or ground pin.", True)
        else:
            # Accept the port name with or without the documented alternate function.
            pins[number] = ProfileRule((name, name.split("-")[0]), ("bidirectional",),
                                       "Configurable MCU port pin; its alternate function does not remove its GPIO capability.")
    PROFILES.append(PartProfile((mpn,), ST, (package,), pins, source))


def find_profile(metadata, pins):
    mpn = metadata.get("MPN") or metadata.get("Part-Nr.") or metadata.get("Value", "")
    matches = [p for p in PROFILES if normalized(mpn) in {normalized(m) for m in p.mpns}]
    if not matches:
        return None, ""
    for profile in matches:
        manufacturer = normalized(metadata.get("Manufacturer", ""))
        package = package_name(metadata.get("Package", ""))
        # Package suffixes may contain dimensions; the lead count itself must match.
        package_ok = any(package == p or (package.startswith(p) and
                         not package[len(p):len(p)+1].isdigit()) for p in profile.packages)
        pinout_ok = set(p.number for p in pins) == set(profile.pins) and all(
            pin_name(p.name) in {pin_name(n) for n in profile.pins[p.number].names} for p in pins)
        if manufacturer in {normalized(m) for m in profile.manufacturers} and package_ok and pinout_ok:
            return profile, ""
    return None, "Profile skipped: manufacturer, package or complete pinout does not match the verified part."
