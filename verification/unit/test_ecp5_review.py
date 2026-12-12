"""Check the boundary between LPF intent, placed I/Os and programmed enums."""
import copy
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'hardware/targets/ecp5-accelerator'))
from ecp5_review import pin_settings


class PinBindingTests(unittest.TestCase):
    def setUp(self):
        self.cells = {
            'link_clk$tr_io': {'type': 'TRELLIS_IO', 'parameters': {'DIR': 'INPUT'},
                'attributes': {'LOC': 'A7', 'NEXTPNR_BEL': 'X29/Y0/PIOA', 'IO_TYPE': 'LVCMOS33',
                    'PULLMODE': 'NONE', 'CLAMP': 'ON', 'HYSTERESIS': 'ON'}},
            'h2c_ready$tr_io': {'type': 'TRELLIS_IO', 'parameters': {'DIR': 'OUTPUT'},
                'attributes': {'LOC': 'A6', 'NEXTPNR_BEL': 'X18/Y0/PIOB', 'IO_TYPE': 'LVCMOS33',
                    'PULLMODE': 'NONE', 'CLAMP': 'ON', 'DRIVE': '8', 'SLEWRATE': 'SLOW'}}}
        self.lpf = '''LOCATE COMP "link_clk" SITE "A7";
IOBUF PORT "link_clk" IO_TYPE=LVCMOS33 PULLMODE=NONE CLAMP=ON HYSTERESIS=ON;
LOCATE COMP "h2c_ready" SITE "A6";
IOBUF PORT "h2c_ready" IO_TYPE=LVCMOS33 PULLMODE=NONE CLAMP=ON DRIVE=8 SLEWRATE=SLOW;
'''
        self.config = '''.tile MIB_R0C29:PIOT0
enum: PIOA.BASE_TYPE INPUT_LVCMOS33
enum: PIOA.PULLMODE NONE
enum: PIOA.CLAMP ON
enum: PIOA.HYSTERESIS ON

.tile MIB_R0C19:PIOT1
enum: PIOB.BASE_TYPE OUTPUT_LVCMOS33
enum: PIOB.PULLMODE NONE
enum: PIOB.CLAMP ON
enum: PIOB.DRIVE 8
enum: PIOB.SLEWRATE SLOW
'''

    def test_matching_physical_and_programmed_modes(self):
        self.assertEqual(set(pin_settings(self.cells, self.lpf, self.config)), {'link_clk', 'h2c_ready'})

    def test_changed_pin_or_placed_drive_is_rejected(self):
        for attribute, value in [('LOC', 'B6'), ('DRIVE', '12'), ('CLAMP', 'OFF')]:
            cells = copy.deepcopy(self.cells)
            cells['h2c_ready$tr_io']['attributes'][attribute] = value
            with self.subTest(attribute=attribute), self.assertRaises(ValueError):
                pin_settings(cells, self.lpf, self.config)

    def test_different_programmed_mode_or_wrong_tile_is_rejected(self):
        for config in [self.config.replace('PIOB.DRIVE 8', 'PIOB.DRIVE 12'),
                       self.config.replace('PIOA.HYSTERESIS ON', 'PIOA.HYSTERESIS OFF'),
                       self.config.replace('MIB_R0C19', 'MIB_R0C20')]:
            with self.subTest(config=config), self.assertRaises(ValueError):
                pin_settings(self.cells, self.lpf, config)

    def test_extra_or_duplicate_constraints_are_rejected(self):
        for lpf in [self.lpf + 'LOCATE COMP "link_clk" SITE "A7";\n',
                    self.lpf.replace('LOCATE COMP "link_clk" SITE "A7";\n', '')]:
            with self.subTest(lpf=lpf), self.assertRaises(ValueError):
                pin_settings(self.cells, lpf, self.config)
        with self.assertRaises(ValueError):
            pin_settings(self.cells, self.lpf, self.config + '\n.tile MIB_R0C30:PIOT1\nenum: PIOB.BASE_TYPE INPUT_LVCMOS33\n')


if __name__ == '__main__':
    unittest.main()
