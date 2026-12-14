"""Checks for pdf_shrink.round_paths. Run: python scripts/qgis/test_pdf_shrink.py (plain Python is enough)."""
from pdf_shrink import decimals_for, format_number, round_paths


def test_page_units():
    # After a 0.48 cm (150 dpi units), 1 decimal keeps the step under 0.1 pt (0.048 pt).
    text = '0.48 0 0 -0.48 0 792 cm\n125.338582 1234.31102 m\n1692.28346 1234.31102 l'
    assert round_paths(text).split('\n')[1:] == ['125.3 1234.3 m', '1692.3 1234.3 l']


def test_scaled_group_keeps_more_decimals_and_restores_after_Q():
    text = ('0.48 0 0 -0.48 0 792 cm\nq\n5.90551181 0 0 5.90551181 60 1222.5 cm\n'
            '1.23456 2.34567 m\nQ\n1.23456 2.34567 l')
    lines = round_paths(text).split('\n')
    assert lines[3] == '1.23 2.35 m'        # scale 2.83 pt per unit, so 2 decimals (0.028 pt)
    assert lines[5] == '1.2 2.3 l'          # back to 0.48 after Q


def test_other_operators_untouched():
    text = ('0.890196078 0.878431372 0.850980392 SCN\n0.520833333 w 1 J 1 j []0  d\n'
            '0 0 Td <002F> Tj\n1 0 0 1 60 1222.50000 cm\nh\nS\nW* n\nQ q')
    assert round_paths(text) == text


def test_malformed_lines_copied():
    text = 'garbage l\n1 2 3 re\n\n'
    assert round_paths(text) == 'garbage l\n1 2 3 re\n\n'


def test_helpers():
    assert decimals_for(1.0) == 1 and decimals_for(0.48) == 1 and decimals_for(10) == 2
    assert decimals_for(0.05) == 0
    assert decimals_for(0) == 6
    assert format_number(-0.04, 1) == '0' and format_number(3.0, 2) == '3' and format_number(12.25, 1) == '12.2'


if __name__ == '__main__':
    for name, fn in list(globals().items()):
        if name.startswith('test_'):
            fn()
            print('ok', name)
