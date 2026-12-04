import gzip
import io
import os
import tempfile
import unittest
import xmltodict
import zipfile
from unittest.mock import patch

from lxml import etree
from openpyxl import Workbook

from app.repositories.compareRecipeMashRepository.addMissingComponentsRepository import (
    AddMissingComponentsRepository,
    ch,
    get_xy,
    ln,
    load_gzip_xml,
    save_gzip_xml,
    set_xy,
    txt,
)
from app.services.compareRecipeMashServices.componentAddRules import is_addable_row, is_fod
from app.services.compareRecipeMashServices.updateRecipeComponentsFromMash import (
    UpdateRecipeComponentsFromMash,
)
from utilities.referenceComponentLocationUtilities import ReferenceComponentLocationUtilities
from view.compareRecipeMashView.compareRecipeMashView import CompareRecipeMashView


NS = 'http://schemas.datacontract.org/2004/07/CO.Phoenix.CyberDataModel.RecipeData'


def q(name):
    return f'{{{NS}}}{name}'


def xy(tag, x_value, y_value):
    node = etree.Element(tag)
    etree.SubElement(node, q('X')).text = str(x_value)
    etree.SubElement(node, q('Y')).text = str(y_value)
    return node


def panel_component(name, part, package, cad_x, cad_y, abs_x, abs_y, rotation, comp_id, link_id):
    element = component(name, part, package, abs_x, abs_y, rotation, comp_id, link_id)
    set_xy(element, cad_x, cad_y, 'RelativeLocation')
    return element


def component(name, part, package, x_value, y_value, rotation, comp_id, link_id):
    element = etree.Element(q('Element'))
    etree.SubElement(element, q('Name')).text = name
    etree.SubElement(element, 'PartNumber').text = part
    etree.SubElement(element, q('TemplateName')).text = part
    etree.SubElement(element, 'PackageName').text = package
    etree.SubElement(element, 'ID').text = str(comp_id)
    etree.SubElement(element, 'LocationLinkID').text = str(link_id)
    element.append(xy('Position', x_value, y_value))
    if rotation:
        etree.SubElement(element, 'RotationZ').text = str(rotation)
    element.append(xy('RelativeLocation', x_value, y_value))
    etree.SubElement(element, 'RelativeRotation').text = str(rotation)
    bodies = etree.SubElement(element, 'Bodies')
    body = etree.SubElement(bodies, q('Body'))
    etree.SubElement(body, 'ID').text = str(comp_id + 1)
    etree.SubElement(body, 'LocationLinkID').text = '0'
    body.append(xy('Position', x_value, y_value + 1))
    etree.SubElement(body, 'TemplateName').text = 'Part\\' + part + '\\Body'
    shape = etree.SubElement(body, 'Shape')
    etree.SubElement(shape, 'ID').text = str(comp_id + 2)
    return element


def board(name, board_id, origin_x, origin_y, parts, fiducials):
    root = etree.Element('Board', nsmap={'a': NS})
    etree.SubElement(root, 'Name').text = name
    etree.SubElement(root, 'ID').text = str(board_id)
    etree.SubElement(root, 'BoardWidth').text = '120'
    etree.SubElement(root, 'BoardHeight').text = '80'
    root.append(xy('Position', origin_x, origin_y))
    fids = etree.SubElement(root, 'Fiducials')
    for fid_name, x_value, y_value in fiducials:
        fiducial = etree.SubElement(fids, q('Fiducial'))
        etree.SubElement(fiducial, 'Name').text = fid_name
        fiducial.append(xy('RelativeLocation', x_value, y_value))
    children = etree.SubElement(root, 'Children')
    for part in parts:
        children.append(part)
    return root


def library(name, key):
    lib = etree.Element(name)
    templates = etree.SubElement(lib, q('RootTemplates'))
    decorators = etree.SubElement(templates, q('_templatePropertyDecorators'))
    item = etree.SubElement(decorators, 'Item')
    etree.SubElement(item, 'Key').text = key
    value = etree.SubElement(item, 'Value')
    etree.SubElement(value, 'TemplateLocation').text = 'Local'
    return lib


def panel(component_id='10'):
    root = etree.Element('Panel', nsmap={'a': NS})
    etree.SubElement(root, 'ID').text = '500'
    variant = etree.SubElement(root, 'Variant')
    etree.SubElement(variant, 'Name').text = 'NO_LOAD'
    excluded = etree.SubElement(variant, 'ExcludedElements')
    item = etree.SubElement(excluded, 'Item')
    etree.SubElement(item, 'ComponentId').text = str(component_id)
    etree.SubElement(item, 'FeatureName').text = 'Body'
    root.append(library('PartLibrary', 'EXISTING'))
    root.append(library('PackageLibrary', 'EXISTING_PKG'))
    return root


def mash_part(part, x_value, y_value, rotation=0, mount='SMD', kind='C'):
    return {
        'component': part,
        'part': part,
        'Type': kind,
        'mount': mount,
        'x': x_value,
        'y': y_value,
        'rotation': rotation,
    }


def write_tree(folder, name, element, declaration=False):
    save_gzip_xml(os.path.join(folder, name), element, declaration)


def components_named(board_element, name):
    children = ch(board_element, 'Children')
    return [child for child in children if txt(child, 'Name') == name]


def component_ids(element):
    return [node.text for node in element.iter() if ln(node) == 'ID' and node.text]


class AddRulesTest(unittest.TestCase):
    def test_only_smd_parts_missing_from_the_recipe_can_be_added(self):
        rows = [
            ['C2', 'empty', 'CAP100', 'SMD', 'C'],
            ['H1', 'empty', 'HDR', 'SMD', 'HMT'],
            ['U1', 'empty', 'CONN', 'SMD', 'THT'],
            ['FM1', 'empty', 'MARK', 'SMD', 'FIDUCIAL'],
            ['FID2', 'empty', 'MARK', 'SMD', 'C'],
            ['R1', 'OLD', 'NEW', 'SMD', 'R'],
            ['D1', 'LED', 'empty', 'empty', 'empty'],
            ['All components validated!!', 'All components validated!!', 'All components validated!!'],
        ]

        service = UpdateRecipeComponentsFromMash()
        self.assertEqual(
            [row[0] for row in rows if is_addable_row(row)],
            ['C2'],
        )
        self.assertEqual(service.get_components_for_update(rows), {'R1': 'NEW', 'D1': 'remove'})
        self.assertTrue(service.validate_table_for_update(rows))
        self.assertTrue(service.validate_table_for_update([rows[0]]))
        self.assertFalse(service.validate_table_for_update([rows[1], rows[2], rows[3]]))
        self.assertFalse(service.validate_table_for_update([rows[-1]]))
        self.assertTrue(is_fod('FOD_1', 'Template_FOD', 'FOD'))
        self.assertFalse(is_fod('C1', 'CAP100', '0402'))

    def test_add_checkbox_starts_enabled(self):
        checkbox = next(
            item for item in CompareRecipeMashView.layout[-1]
            if item.get('key') == '-ADD_COMPONENTS-'
        )
        self.assertFalse(checkbox['disabled'])

    def test_angle_search_with_no_shared_components_does_not_fail(self):
        recipe = {'data': {'Board': {'Children': {'a:Element': [
            {'a:Name': 'C1', 'RelativeLocation': {'a:X': '1', 'a:Y': '2'}},
        ]}}}}
        mash = {'mash_data': {'R9': {'x': 3, 'y': 4}}}

        angle = ReferenceComponentLocationUtilities().search_mash_angle_against_recipe(mash, recipe)

        self.assertEqual(angle, 360)


class AddMissingComponentsTest(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.fiducials = (('FM1', 0, 0), ('FM2', 100, 0), ('FM3', 0, 50))
        self.boards = {
            '0.board': board('B1', 1, 0, 0, [
                component('C1', 'CAP100', '0402', 10, 20, 0, 10, 100),
                component('R1', 'RES100', '0603', 60, 20, 0, 20, 110),
            ], self.fiducials),
            '1.board': board('B2', 2, 200, 0, [
                panel_component('C1', 'CAP100', '0402', 10, 20, 210, 20, 0, 30, 100),
                panel_component('R1', 'RES100', '0603', 60, 20, 260, 20, 0, 40, 110),
            ], self.fiducials),
        }
        self.panel = panel()
        write_tree(self.folder.name, '0.board', self.boards['0.board'])
        write_tree(self.folder.name, '1.board', self.boards['1.board'])
        write_tree(self.folder.name, 'Panel', self.panel, declaration=True)
        self.mash = {
            'FM1': mash_part('FM1', 0, 0, kind='FIDUCIAL'),
            'FM2': mash_part('FM2', 100, 0, kind='FIDUCIAL'),
            'FM3': mash_part('FM3', 0, 50, kind='FIDUCIAL'),
            'C1': mash_part('CAP100', 10, 20, 0),
            'R1': mash_part('RES100', 60, 20, 0, kind='R'),
            'C2': mash_part('CAP100', 30, 25, 90),
            'C10': mash_part('CAP100', 40, 25, 0),
            'H1': mash_part('HDR', 15, 15, 0, kind='HMT'),
            'U1': mash_part('CONN', 16, 16, 0, kind='THT'),
            'FM9': mash_part('MARK', 5, 5, 0, kind='FIDUCIAL'),
            'D9': mash_part('UNKNOWN', 12, 12, 0),
            'C9': mash_part('CAP100', 500, 500, 0),
        }

    def tearDown(self):
        self.folder.cleanup()

    def test_adds_missing_smd_parts_and_skips_tht_hmt_and_fiducials(self):
        result = AddMissingComponentsRepository().add(
            self.folder.name,
            self.mash,
            {},
            ['C2', 'C10', 'H1', 'U1', 'FM9', 'D9', 'C9'],
        )
        report = '\n'.join(result['lines'])

        self.assertIn('HMT parts are not added', report)
        self.assertIn('THT parts are not added', report)
        self.assertIn('fiducials are not added', report)
        self.assertIn('using last template C1 (CAP100)', report)
        self.assertIn('outside the board', report)
        self.assertEqual(result['part_numbers'], ['CAP100', 'CAP100', 'UNKNOWN'])

        first = load_gzip_xml(os.path.join(self.folder.name, '0.board'))
        second = load_gzip_xml(os.path.join(self.folder.name, '1.board'))
        saved_panel = load_gzip_xml(os.path.join(self.folder.name, 'Panel'))
        self.assertEqual([txt(child, 'Name') for child in ch(first, 'Children')], ['C1', 'C2', 'C10', 'D9', 'R1'])
        for blocked in ('H1', 'U1', 'FM9', 'C9'):
            self.assertEqual(components_named(first, blocked), [])
            self.assertEqual(components_named(second, blocked), [])

        kept = components_named(first, 'C1')[0]
        self.assertEqual(get_xy(kept, 'RelativeLocation'), (10.0, 20.0))
        added = components_named(first, 'C2')[0]
        shifted = components_named(second, 'C2')[0]
        self.assertEqual(get_xy(added, 'RelativeLocation'), (30.0, 25.0))
        self.assertEqual(float(txt(added, 'RelativeRotation')), 90.0)
        self.assertEqual(txt(added, 'PartNumber'), 'CAP100')
        self.assertEqual(txt(added, 'PackageName'), '0402')
        self.assertEqual(get_xy(added), (30.0, 25.0))
        self.assertEqual(get_xy(shifted), (230.0, 25.0))
        self.assertEqual(get_xy(shifted, 'RelativeLocation'), (30.0, 25.0))
        body = ch(ch(added, 'Bodies'), 'Body')
        self.assertEqual(get_xy(body), (29.0, 25.0))
        self.assertEqual(txt(body, 'TemplateName'), 'Part\\CAP100\\Body')
        self.assertEqual(txt(added, 'LocationLinkID'), txt(shifted, 'LocationLinkID'))
        self.assertNotEqual(txt(added, 'ID'), txt(shifted, 'ID'))
        self.assertEqual(txt(body, 'LocationLinkID'), '0')
        borrowed = components_named(first, 'D9')[0]
        self.assertEqual(txt(borrowed, 'PartNumber'), 'UNKNOWN')
        self.assertEqual(txt(borrowed, 'PackageName'), '0402')
        self.assertEqual(get_xy(borrowed, 'RelativeLocation'), (12.0, 12.0))
        borrowed_body = ch(ch(borrowed, 'Bodies'), 'Body')
        self.assertEqual(txt(borrowed_body, 'TemplateName'), 'Part\\UNKNOWN\\Body')

        every_id = component_ids(first) + component_ids(second) + component_ids(saved_panel)
        self.assertEqual(len(every_id), len(set(every_id)))
        self.assertNotIn('12', component_ids(added))

        excluded = [
            txt(node, 'ComponentId')
            for node in saved_panel.iter()
            if ln(node) == 'Item' and txt(node, 'FeatureName') == 'Body'
        ]
        self.assertIn(txt(added, 'ID'), excluded)
        self.assertIn(txt(shifted, 'ID'), excluded)
        self.assertEqual(excluded.count(txt(added, 'ID')), 1)
        part_keys = [node.text for node in saved_panel.iter() if ln(node) == 'Key']
        self.assertIn('CAP100', part_keys)
        self.assertIn('0402', part_keys)
        locations = []
        for item in saved_panel.iter():
            if ln(item) == 'Item' and txt(item, 'Key') in ('CAP100', '0402'):
                locations.append(txt(ch(item, 'Value'), 'TemplateLocation'))
        self.assertEqual(locations, ['Shared', 'Shared'])
        with gzip.open(os.path.join(self.folder.name, 'Panel'), 'rb') as handle:
            parsed = xmltodict.parse(handle.read())
        reloaded = etree.fromstring(xmltodict.unparse(parsed).encode('utf-8'))
        reloaded_keys = [node.text for node in reloaded.iter() if ln(node) == 'Key']
        self.assertIn('CAP100', reloaded_keys)
        self.assertIn('0402', reloaded_keys)

        again = AddMissingComponentsRepository().add(self.folder.name, self.mash, {}, ['C2'])
        self.assertIn('already in the recipe', '\n'.join(again['lines']))
        reloaded = load_gzip_xml(os.path.join(self.folder.name, '0.board'))
        self.assertEqual(len(components_named(reloaded, 'C2')), 1)

    def test_fod_is_never_used_as_a_template(self):
        fod = component('FOD_1', 'Template_FOD', 'FOD', 70, 30, 0, 50, 120)
        write_tree(self.folder.name, '0.board', board('B1', 1, 0, 0, [
            component('C1', 'CAP100', '0402', 10, 20, 0, 10, 100),
            component('R1', 'RES100', '0603', 60, 20, 0, 20, 110),
            fod,
        ], self.fiducials))
        mash = dict(self.mash)
        mash['Q1'] = mash_part('Template_FOD', 18, 18, 0)

        unknown = AddMissingComponentsRepository().add(self.folder.name, self.mash, {}, ['D9'])
        unknown_report = '\n'.join(unknown['lines'])
        self.assertIn('using last template R1 (RES100)', unknown_report)
        self.assertNotIn('FOD', unknown_report)
        saved = load_gzip_xml(os.path.join(self.folder.name, '0.board'))
        added = components_named(saved, 'D9')[0]
        self.assertEqual(txt(added, 'PackageName'), '0603')
        self.assertEqual(txt(added, 'PartNumber'), 'UNKNOWN')

        matched = AddMissingComponentsRepository().add(self.folder.name, mash, {}, ['Q1'])
        matched_report = '\n'.join(matched['lines'])
        self.assertIn('using last template R1 (RES100)', matched_report)
        self.assertNotIn('FOD_1', matched_report)
        saved = load_gzip_xml(os.path.join(self.folder.name, '0.board'))
        copied = components_named(saved, 'Q1')[0]
        self.assertEqual(txt(copied, 'PartNumber'), 'Template_FOD')
        self.assertEqual(txt(copied, 'PackageName'), '0603')
        self.assertEqual(txt(ch(ch(copied, 'Bodies'), 'Body'), 'TemplateName'), 'Part\\Template_FOD\\Body')

    def test_part_without_template_uses_the_last_component_on_the_board(self):
        result = AddMissingComponentsRepository().add(
            self.folder.name,
            self.mash,
            {},
            ['D9'],
        )
        report = '\n'.join(result['lines'])

        self.assertIn('using last template R1 (RES100)', report)
        self.assertEqual(result['part_numbers'], ['UNKNOWN'])
        saved = load_gzip_xml(os.path.join(self.folder.name, '0.board'))
        added = components_named(saved, 'D9')[0]
        self.assertEqual(txt(added, 'PartNumber'), 'UNKNOWN')
        self.assertEqual(txt(added, 'PackageName'), '0603')
        self.assertEqual(txt(ch(ch(added, 'Bodies'), 'Body'), 'TemplateName'), 'Part\\UNKNOWN\\Body')

    def test_package_angle_offset_and_mirrored_mash_are_applied(self):
        folder = tempfile.TemporaryDirectory()
        try:
            rotated = board('B1', 1, 0, 0, [
                component('C1', 'CAP100', '0402', 10, 20, 90, 10, 100),
            ], self.fiducials)
            write_tree(folder.name, '0.board', rotated)
            mash = {
                'FM1': mash_part('FM1', 0, 0, kind='FIDUCIAL'),
                'FM2': mash_part('FM2', 100, 0, kind='FIDUCIAL'),
                'FM3': mash_part('FM3', 0, 50, kind='FIDUCIAL'),
                'C1': mash_part('CAP100', 10, 20, 0),
                'C5': mash_part('CAP100', 20, 20, 180),
            }
            AddMissingComponentsRepository().add(folder.name, mash, {}, ['C5'])
            saved = load_gzip_xml(os.path.join(folder.name, '0.board'))
            self.assertEqual(float(txt(components_named(saved, 'C5')[0], 'RelativeRotation')), 270.0)

            mirrored = board('B1', 1, 0, 0, [
                component('C1', 'CAP100', '0402', 10, 10, 0, 10, 100),
            ], self.fiducials)
            write_tree(folder.name, '0.board', mirrored)
            mash = {
                'FM1': mash_part('FM1', 0, 0, kind='FIDUCIAL'),
                'FM2': mash_part('FM2', 100, 0, kind='FIDUCIAL'),
                'FM3': mash_part('FM3', 0, -50, kind='FIDUCIAL'),
                'C1': mash_part('CAP100', 10, -10, 0),
                'C4': mash_part('CAP100', 40, -15, 90),
            }
            result = AddMissingComponentsRepository().add(folder.name, mash, {}, ['C4'])
            saved = load_gzip_xml(os.path.join(folder.name, '0.board'))
            placed = components_named(saved, 'C4')[0]
            self.assertEqual(get_xy(placed, 'RelativeLocation'), (40.0, 15.0))
            self.assertEqual(float(txt(placed, 'RelativeRotation')), 270.0)
            self.assertIn('mirror=yes', '\n'.join(result['lines']))
        finally:
            folder.cleanup()

    def test_mirrored_board_keeps_coordinates_on_the_negative_axes(self):
        # mirror + 180 turns positive mash X into negative board X. That is still on the board.
        folder = tempfile.TemporaryDirectory()
        try:
            write_tree(folder.name, '0.board', board('B1', 1, 0, 0, [
                component('C1', 'CAP100', '0402', 10, 20, 0, 10, 100),
            ], self.fiducials))
            mash = {
                'FM1': mash_part('FM1', 0, 0, kind='FIDUCIAL'),
                'FM2': mash_part('FM2', -100, 0, kind='FIDUCIAL'),
                'FM3': mash_part('FM3', 0, 50, kind='FIDUCIAL'),
                'C1': mash_part('CAP100', -10, 20, 0),
                'D2': mash_part('CAP100', 30, 40, 0),
                'C9': mash_part('CAP100', -500, 40, 0),
            }
            result = AddMissingComponentsRepository().add(folder.name, mash, {}, ['D2', 'C9'])
            report = '\n'.join(result['lines'])

            self.assertIn('mirror=yes', report)
            saved = load_gzip_xml(os.path.join(folder.name, '0.board'))
            placed = components_named(saved, 'D2')[0]
            self.assertEqual(get_xy(placed, 'RelativeLocation'), (-30.0, 40.0))
            self.assertEqual(components_named(saved, 'C9'), [])
            self.assertIn('outside the board', report)
        finally:
            folder.cleanup()

    def test_absolute_position_is_copied_from_the_parts_already_on_the_board(self):
        # The shift is whatever the existing part shows. It is not the board width.
        folder = tempfile.TemporaryDirectory()
        try:
            origin_x, origin_y = 10.628, 7.896
            cad_x, cad_y = -149.004, 147.317
            absolute_x, absolute_y = 44.105, 155.214
            existing = component('CN1347', 'CAP100', '0402', cad_x, cad_y, 0, 10, 100)
            recipe = board('B1', 1, origin_x, origin_y, [existing], self.fiducials)
            ch(recipe, 'BoardWidth').text = '90'
            ch(recipe, 'BoardHeight').text = '80'
            set_xy(existing, absolute_x, absolute_y)
            set_xy(ch(ch(existing, 'Bodies'), 'Body'), absolute_x + 0.5, absolute_y)
            write_tree(folder.name, '0.board', recipe)
            mash = {
                'FM1': mash_part('FM1', 0, 0, kind='FIDUCIAL'),
                'FM2': mash_part('FM2', -100, 0, kind='FIDUCIAL'),
                'FM3': mash_part('FM3', 0, 50, kind='FIDUCIAL'),
                'CN1347': mash_part('CAP100', -cad_x, cad_y, 0),
                'C21109': mash_part('CAP100', 30, 40, 0),
            }
            result = AddMissingComponentsRepository().add(folder.name, mash, {}, ['C21109'])
            report = '\n'.join(result['lines'])

            shift_x = absolute_x - origin_x - cad_x
            shift_y = absolute_y - origin_y - cad_y
            saved = load_gzip_xml(os.path.join(folder.name, '0.board'))
            placed = components_named(saved, 'C21109')[0]
            self.assertEqual(get_xy(placed, 'RelativeLocation'), (-30.0, 40.0))
            self.assertAlmostEqual(get_xy(placed)[0], origin_x + shift_x - 30, delta=0.0001)
            self.assertAlmostEqual(get_xy(placed)[1], origin_y + shift_y + 40, delta=0.0001)
            self.assertNotAlmostEqual(get_xy(placed)[0], origin_x - 30, delta=1)
            body = ch(ch(placed, 'Bodies'), 'Body')
            self.assertAlmostEqual(get_xy(body)[0], origin_x + shift_x - 30 + 0.5, delta=0.0001)
            self.assertAlmostEqual(get_xy(body)[1], origin_y + shift_y + 40, delta=0.0001)
            self.assertIn('absolute shift', report)
            kept = components_named(saved, 'CN1347')[0]
            self.assertEqual(get_xy(kept, 'RelativeLocation'), (cad_x, cad_y))
            self.assertEqual(get_xy(kept), (absolute_x, absolute_y))
        finally:
            folder.cleanup()

    def test_absolute_shift_follows_existing_parts_when_it_is_not_the_board_size(self):
        folder = tempfile.TemporaryDirectory()
        try:
            existing = component('C1', 'CAP100', '0402', 10, 20, 0, 10, 100)
            recipe = board('B1', 1, 5, 4, [existing], self.fiducials)
            set_xy(existing, 5 + 10 + 25, 4 + 20 - 12)
            write_tree(folder.name, '0.board', recipe)
            mash = {
                'FM1': mash_part('FM1', 0, 0, kind='FIDUCIAL'),
                'FM2': mash_part('FM2', 100, 0, kind='FIDUCIAL'),
                'FM3': mash_part('FM3', 0, 50, kind='FIDUCIAL'),
                'C1': mash_part('CAP100', 10, 20, 0),
                'C2': mash_part('CAP100', 30, 25, 0),
            }
            AddMissingComponentsRepository().add(folder.name, mash, {}, ['C2'])
            saved = load_gzip_xml(os.path.join(folder.name, '0.board'))
            placed = components_named(saved, 'C2')[0]
            self.assertEqual(get_xy(placed, 'RelativeLocation'), (30.0, 25.0))
            self.assertEqual(get_xy(placed), (60.0, 17.0))
        finally:
            folder.cleanup()

    def test_absolute_shift_is_applied_before_the_board_rotation(self):
        folder = tempfile.TemporaryDirectory()
        try:
            existing = component('C1', 'CAP100', '0402', 10, 20, 0, 10, 100)
            etree.SubElement(existing, 'RotationZ').text = '90'
            recipe = board('B1', 1, 5, 4, [existing], self.fiducials)
            rotation = etree.Element('RotationZ')
            rotation.text = '90'
            ch(recipe, 'Position').addnext(rotation)
            set_xy(existing, -3, 39)
            write_tree(folder.name, '0.board', recipe)
            mash = {
                'FM1': mash_part('FM1', 0, 0, kind='FIDUCIAL'),
                'FM2': mash_part('FM2', 100, 0, kind='FIDUCIAL'),
                'FM3': mash_part('FM3', 0, 50, kind='FIDUCIAL'),
                'C1': mash_part('CAP100', 10, 20, 0),
                'C2': mash_part('CAP100', 30, 25, 0),
            }
            AddMissingComponentsRepository().add(folder.name, mash, {}, ['C2'])
            saved = load_gzip_xml(os.path.join(folder.name, '0.board'))
            placed = components_named(saved, 'C2')[0]
            self.assertEqual(get_xy(placed, 'RelativeLocation'), (30.0, 25.0))
            self.assertEqual(get_xy(placed), (-8.0, 59.0))
            self.assertEqual(float(txt(placed, 'RotationZ')), 90.0)
            self.assertEqual(float(txt(placed, 'RelativeRotation')), 0.0)
        finally:
            folder.cleanup()

    def test_flipped_cad_axis_is_copied_from_existing_parts(self):
        folder = tempfile.TemporaryDirectory()
        try:
            first = component('C1', 'CAP100', '0402', 10, 20, 0, 10, 100)
            second = component('R1', 'RES100', '0603', 60, 20, 0, 20, 110)
            set_xy(first, 40, 20)
            set_xy(second, -10, 20)
            write_tree(folder.name, '0.board', board('B1', 1, 0, 0, [first, second], self.fiducials))
            mash = {
                'FM1': mash_part('FM1', 0, 0, kind='FIDUCIAL'),
                'FM2': mash_part('FM2', 100, 0, kind='FIDUCIAL'),
                'FM3': mash_part('FM3', 0, 50, kind='FIDUCIAL'),
                'C1': mash_part('CAP100', 10, 20, 0),
                'R1': mash_part('RES100', 60, 20, 0, kind='R'),
                'C2': mash_part('CAP100', 30, 25, 0),
            }
            result = AddMissingComponentsRepository().add(folder.name, mash, {}, ['C2'])
            saved = load_gzip_xml(os.path.join(folder.name, '0.board'))
            placed = components_named(saved, 'C2')[0]
            self.assertEqual(get_xy(placed, 'RelativeLocation'), (30.0, 25.0))
            self.assertEqual(get_xy(placed), (20.0, 25.0))
            self.assertIn('x flipped', '\n'.join(result['lines']))
        finally:
            folder.cleanup()

    def test_absolute_angle_offset_is_copied_from_existing_parts(self):
        folder = tempfile.TemporaryDirectory()
        try:
            existing = component('C1', 'CAP100', '0402', 10, 20, 0, 10, 100)
            etree.SubElement(existing, 'RotationZ').text = '180'
            write_tree(folder.name, '0.board', board('B1', 1, 0, 0, [existing], self.fiducials))
            mash = {
                'FM1': mash_part('FM1', 0, 0, kind='FIDUCIAL'),
                'FM2': mash_part('FM2', 100, 0, kind='FIDUCIAL'),
                'FM3': mash_part('FM3', 0, 50, kind='FIDUCIAL'),
                'C1': mash_part('CAP100', 10, 20, 0),
                'C2': mash_part('CAP100', 30, 25, 0),
            }
            AddMissingComponentsRepository().add(folder.name, mash, {}, ['C2'])
            saved = load_gzip_xml(os.path.join(folder.name, '0.board'))
            placed = components_named(saved, 'C2')[0]
            self.assertEqual(float(txt(placed, 'RelativeRotation')), 0.0)
            self.assertEqual(float(txt(placed, 'RotationZ')), 180.0)
            self.assertEqual(get_xy(placed), (30.0, 25.0))
        finally:
            folder.cleanup()

    def test_parts_that_disagree_keep_the_board_origin_placement(self):
        folder = tempfile.TemporaryDirectory()
        try:
            first = component('C1', 'CAP100', '0402', 10, 20, 0, 10, 100)
            second = component('R1', 'RES100', '0603', 60, 20, 0, 20, 110)
            set_xy(first, 10, 20)
            set_xy(second, 90, 50)
            write_tree(folder.name, '0.board', board('B1', 1, 0, 0, [first, second], self.fiducials))
            mash = {
                'FM1': mash_part('FM1', 0, 0, kind='FIDUCIAL'),
                'FM2': mash_part('FM2', 100, 0, kind='FIDUCIAL'),
                'FM3': mash_part('FM3', 0, 50, kind='FIDUCIAL'),
                'C1': mash_part('CAP100', 10, 20, 0),
                'R1': mash_part('RES100', 60, 20, 0, kind='R'),
                'C2': mash_part('CAP100', 30, 25, 0),
            }
            result = AddMissingComponentsRepository().add(folder.name, mash, {}, ['C2'])
            saved = load_gzip_xml(os.path.join(folder.name, '0.board'))
            placed = components_named(saved, 'C2')[0]
            self.assertEqual(get_xy(placed), (30.0, 25.0))
            self.assertIn('do not share one CAD-to-absolute placement', '\n'.join(result['lines']))
        finally:
            folder.cleanup()


class UpdateRecipeFromMashTest(unittest.TestCase):
    def test_update_writes_added_parts_into_the_recipe(self):
        with tempfile.TemporaryDirectory() as folder:
            recipe_path = os.path.join(folder, 'demo_top.recipe')
            board_element = board('B1', 1, 0, 0, [
                component('C1', 'CAP100', '0402', 10, 20, 0, 10, 100),
                component('R1', 'RES100', '0603', 60, 20, 0, 20, 110),
            ], (('FM1', 0, 0), ('FM2', 100, 0), ('FM3', 0, 50)))
            panel_element = panel()
            with zipfile.ZipFile(recipe_path, 'w') as archive:
                for name, element in (('0.board', board_element), ('Panel', panel_element)):
                    payload = io.BytesIO()
                    xml = etree.tostring(element, xml_declaration=True, encoding='utf-8')
                    with gzip.GzipFile(fileobj=payload, mode='wb') as handle:
                        handle.write(xml)
                    archive.writestr(name, payload.getvalue())
            mash_path = os.path.join(folder, 'mash.xlsx')
            workbook = Workbook()
            sheet = workbook.active
            sheet.append(['Name', 'Part Number', 'Description', 'X', 'Y', 'Rotation', 'Side', 'Mount', 'Type', 'Remarks'])
            sheet.append(['FM1', 'MARK', '', 0, 0, 0, 'TOP', 'SMD', 'FIDUCIAL', ''])
            sheet.append(['FM4', 'MARK', '', 0, 0, 0, 'BOT', 'SMD', 'FIDUCIAL', ''])
            sheet.append(['C1', 'CAP100', '', 10, 20, 0, 'TOP', 'SMD', 'C', ''])
            workbook.save(mash_path)

            table = [[
                ['C2', 'empty', 'CAP100', 'SMD', 'C'],
                ['H1', 'empty', 'HDR', 'SMD', 'HMT'],
                ['U2', 'empty', 'CONN', 'SMD', 'THT'],
                ['FM1', 'empty', 'MARK', 'SMD', 'FIDUCIAL'],
            ], {'mash_data': {
                'C1': mash_part('CAP100', 10, 20, 0),
                'R1': mash_part('RES100', 60, 20, 0, kind='R'),
                'C2': mash_part('CAP100', 30, 25, 90),
                'H1': mash_part('HDR', 15, 15, kind='HMT'),
                'U2': mash_part('CONN', 16, 16, kind='THT'),
                'FM1': mash_part('MARK', 0, 0, kind='FIDUCIAL'),
            }, 'recipe_data': {}}]
            actions = {'REMOVE_COMPONENTS': False, 'REMOVE_FODS': False, 'ADD_COMPONENTS': True}
            with patch(
                'app.services.compareRecipeMashServices.updateRecipeComponentsFromMash.'
                'updatePanel.SetUpdatedPartsToSharedRepository.main',
                return_value=None,
            ) as shared:
                summary = UpdateRecipeComponentsFromMash().main(table, recipe_path, actions, mash_path)

            self.assertIn('C2:', summary)
            self.assertIn('HMT parts are not added', summary)
            self.assertIn('THT parts are not added', summary)
            self.assertIn('fiducials are not added', summary)
            self.assertIn('CAP100', shared.call_args.args[0])
            with zipfile.ZipFile(recipe_path) as archive:
                payload = gzip.decompress(archive.read('0.board'))
            saved = etree.fromstring(payload)
            self.assertEqual(len(components_named(saved, 'C2')), 1)
            self.assertEqual(get_xy(components_named(saved, 'C2')[0], 'RelativeLocation'), (30.0, 25.0))
            self.assertEqual(components_named(saved, 'H1'), [])
            self.assertEqual(components_named(saved, 'U2'), [])
            self.assertEqual(components_named(saved, 'FM1'), [])
            fiducials, error = UpdateRecipeComponentsFromMash.read_mash_fiducials(mash_path, recipe_path)
            self.assertEqual(error, '')
            self.assertIn('FM1', fiducials)
            self.assertNotIn('FM4', fiducials)
            self.assertNotIn('C1', fiducials)


if __name__ == '__main__':
    unittest.main()
