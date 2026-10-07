"""Exercise resulting electrical types with KiCad's actual ERC engine."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from uuid import uuid4

from apium_lib.pin_mode_matching import match_pins
from apium_lib.pin_modes import symbol_snapshot

FIXTURE = Path(__file__).parent / "fixtures" / "pin_mode_examples.kicad_sym"


def kicad_cli():
    configured = os.environ.get("KICAD_CLI") or shutil.which("kicad-cli")
    if configured:
        return configured
    if os.name == "nt":
        for version in ("10.0", "9.0"):
            candidate = Path(os.environ.get("ProgramFiles", "C:/Program Files")) / "KiCad" / version / "bin/kicad-cli.exe"
            if candidate.exists():
                return str(candidate)
    return None


def schematic(entries):
    """Each (mode, net) is a package lead; equal net names connect by labels."""
    root_id = str(uuid4())
    definitions, instances, connections = [], [], []
    effects = '(effects (font (size 1.27 1.27)))'
    for i, (mode, net) in enumerate(entries, 1):
        name, ref, uid = f"Lead{i}", f"U{i}", str(uuid4())
        x, y = 25.4 + (i % 5) * 38.1, 25.4 + (i // 5) * 25.4
        definitions.append(f'''(symbol "Test:{name}" (pin_names (offset 0))
          (in_bom yes) (on_board yes)
          (property "Reference" "U" (at 0 2.54 0) {effects})
          (property "Value" "{name}" (at 0 5.08 0) {effects})
          (symbol "{name}_1_1" (pin {mode} line (at 0 0 0) (length 2.54)
            (name "LEAD" {effects}) (number "1" {effects}))))''')
        instances.append(f'''(symbol (lib_id "Test:{name}") (at {x} {y} 0) (unit 1)
          (in_bom yes) (on_board yes) (dnp no) (uuid "{uid}")
          (property "Reference" "{ref}" (at {x} {y+2.54} 0) {effects})
          (property "Value" "{name}" (at {x} {y+5.08} 0) {effects})
          (pin "1" (uuid "{uuid4()}"))
          (instances (project "erc_cases" (path "/{root_id}" (reference "{ref}") (unit 1)))))''')
        if net:
            connections.append(f'''(wire (pts (xy {x} {y}) (xy {x-5.08} {y}))
              (stroke (width 0) (type default)) (uuid "{uuid4()}"))
              (label "{net}" (at {x-5.08} {y} 0) {effects} (uuid "{uuid4()}"))''')
    return f'''(kicad_sch (version 20250114) (generator "eeschema")
       (uuid "{root_id}") (paper "A4")
       (lib_symbols {" ".join(definitions)})
       {" ".join(connections)} {" ".join(instances)})'''


@unittest.skipUnless(kicad_cli(), "KiCad CLI not installed; set KICAD_CLI to run ERC examples")
class PinModeERCTests(unittest.TestCase):
    def modes(self, part):
        snapshot = symbol_snapshot(FIXTURE.read_bytes(), part)
        results = match_pins(snapshot, "IC")
        return {pin.number: results[pin.identity].automatic_mode for pin in snapshot.pins}

    def erc(self, entries):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "erc_cases.kicad_sch"
            report = path.with_suffix(".json")
            path.write_text(schematic(entries), encoding="utf-8")
            process = subprocess.run([kicad_cli(), "sch", "erc", "--format", "json", "--severity-all",
                                      "--output", str(report), str(path)], capture_output=True, text=True, timeout=45)
            self.assertEqual(process.returncode, 0, process.stdout + process.stderr)
            data = json.loads(report.read_text(encoding="utf-8"))
            violations = [v for sheet in data["sheets"] for v in sheet["violations"]]
            # Library-table checks are unrelated to these self-contained electrical examples.
            return [v for v in violations if v["type"] not in
                    ("lib_symbol_issues", "lib_symbol_mismatch", "lib_symbol_missing", "lib_symbol_not_found")]

    def test_supply_is_driven_and_unpowered_input_is_reported(self):
        modes = self.modes("TLV75533PDBVR")
        self.assertFalse(self.erc([(modes["5"], "PWR"), (modes["1"], "PWR")]))
        missing = self.erc([(modes["1"], "PWR"), ("passive", "PWR")])
        self.assertTrue(any(v["type"] == "power_pin_not_driven" for v in missing), missing)

    def test_bus_buffers_and_sda_preserve_bus_compatibility(self):
        buffer_mode = self.modes("SN74HCT125DR")["3"]
        sda = self.modes("24LC04BT-E_OT")["3"]
        self.assertFalse(self.erc([(buffer_mode, "BUS"), (buffer_mode, "BUS"), ("input", "BUS")]))
        self.assertFalse(self.erc([(sda, "SDA"), (sda, "SDA"), ("passive", "SDA")]))

    def test_nc_semantics_are_distinct(self):
        free = self.modes("TLV75533PDBVR")["4"]
        forbidden = self.modes("MAX31865ATP_T")["17"]
        self.assertFalse(self.erc([(free, "GND"), ("power_out", "GND"), (forbidden, None)]))
        violations = self.erc([(forbidden, "GND"), ("power_out", "GND")])
        self.assertTrue(any(v["type"] == "no_connect_connected" for v in violations), violations)

    def test_common_output_has_one_driver(self):
        modes = self.modes("BTS5030-1EJA")
        self.assertFalse(self.erc([(modes[n], "OUT") for n in ("6", "7", "8")] + [("power_in", "OUT")]))
        violations = self.erc([("power_out", "OUT"), ("power_out", "OUT"), ("power_in", "OUT")])
        self.assertTrue(any(v["type"] == "pin_to_pin" for v in violations), violations)


if __name__ == "__main__":
    unittest.main()
