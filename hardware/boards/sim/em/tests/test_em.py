"""Numerical report checks; no field solver needed."""
import importlib.util
from pathlib import Path
import tempfile
import unittest

spec=importlib.util.spec_from_file_location('em',Path(__file__).parents[1]/'run.py')
em=importlib.util.module_from_spec(spec)
spec.loader.exec_module(em)


class EMReportTests(unittest.TestCase):
    def test_matched_forward_wave_and_receiving_port_current_direction(self):
        self.assertEqual(em.voltage_waves(1,.02),(1,0))
        self.assertEqual(em.voltage_waves(1,-.02),(0,1))

    def test_open_and_short_reflection_signs(self):
        a,b=em.voltage_waves(1,0)
        self.assertEqual(b/a,1)
        a,b=em.voltage_waves(0,.02)
        self.assertEqual(b/a,-1)

    def test_interpolation_compares_complex_values_not_only_magnitudes(self):
        result=em.compare([(2,1j)],[(1,1+0j),(3,1+0j)])
        self.assertAlmostEqual(result['complex_max_difference'],2**.5)

    def test_interpolation_preserves_linear_complex_function(self):
        result=em.compare([(2,2+3j)],[(1,1+2j),(3,3+4j)])
        self.assertEqual(result['complex_max_difference'],0)

    def test_disjoint_bands_are_not_zero_error(self):
        with self.assertRaises(ValueError):em.compare([(0,0j)],[(1,0j),(2,0j)])

    def test_nonfinite_or_reversed_frequency_data_rejected(self):
        for rows in ['200,nan,0\n300,0,0\n','300,0,0\n200,0,0\n']:
            with tempfile.TemporaryDirectory() as d:
                path=Path(d)/'s.csv'
                path.write_text('Frequency [MHz], re(S0-0), im(S0-0)\n'+rows)
                with self.assertRaises(ValueError):em.read_s(path)

    def test_transmission_reads_correct_column(self):
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/'s.csv'
            path.write_text('Frequency [MHz], re(S0-0), re(S1-0), im(S0-0), im(S1-0), \n'
                            '200,0.1,0.8,0.2,-0.3,\n300,0.2,0.7,0.3,-0.4,\n')
            self.assertEqual(em.read_s(path,transmission=True)[0][1],.8-.3j)


if __name__=='__main__':unittest.main()
