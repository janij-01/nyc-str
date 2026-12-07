import importlib.util,unittest
from pathlib import Path
spec=importlib.util.spec_from_file_location('clean',Path(__file__).parents[1]/'pipeline/clean.py');clean=importlib.util.module_from_spec(spec);spec.loader.exec_module(clean)
class NormalizationTests(unittest.TestCase):
    def test_missing_and_zero_prices_stay_missing(self):
        for v in ['',None,'NaN','$0.00','$0.004','-5','infinity']:
            self.assertIsNone(clean.price(v))
        self.assertEqual(clean.price('$1,234.50'),1234.5)
    def test_fractional_counts_are_not_truncated(self):
        self.assertIsNone(clean.integer('1.5',0));self.assertEqual(clean.integer('1.0',0),1)
        self.assertEqual(clean.integer('0',0),0);self.assertIsNone(clean.integer('-1',0))
    def test_listing_ids_do_not_pass_through_float(self):
        self.assertEqual(clean.text('1234567890123456789'),'1234567890123456789')
    def test_borough_is_part_of_neighborhood_identity(self):
        self.assertNotEqual(clean.key('Queens','Murray Hill'),clean.key('Manhattan','Murray Hill'))
if __name__=='__main__':unittest.main()
