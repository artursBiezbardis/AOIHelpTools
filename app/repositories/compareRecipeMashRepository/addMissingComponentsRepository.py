import copy
import gzip
import math
import os
import re
import statistics
from collections import Counter
from itertools import combinations, permutations

from lxml import etree

import app.services.compareRecipeMashServices.componentAddRules as rules


PARSER = etree.XMLParser(huge_tree=True)
FEATURE_GROUPS = (
    'Bodies', 'Leads', 'Gaps', 'Polarities', 'Texts', 'Pads', 'SolderPastes',
    'FODs', 'ReferenceAreas', 'ComponentReferenceAreas', 'Barcodes', 'WireGroups', 'Fiducials',
)
SCALES = (1.0, 0.0254, 25.4, 0.001)


def ln(element):
    return etree.QName(element).localname


def ch(element, name):
    if element is None:
        return None
    for child in element:
        if ln(child) == name:
            return child
    return None


def txt(element, name):
    child = ch(element, name)
    if child is None or child.text is None:
        return None
    return child.text


def setxt(element, name, value):
    node = ch(element, name)
    if node is None:
        namespace = etree.QName(element).namespace
        tag = f'{{{namespace}}}{name}' if namespace else name
        node = etree.Element(tag)
        element.append(node)
    node.text = '' if value is None else str(value)
    return node


def fmt(value):
    value = round(float(value), 6)
    if abs(value - round(value)) < 1e-9:
        return str(int(round(value)))
    return repr(value)


def get_xy(element, tag='Position'):
    point = ch(element, tag)
    return float(txt(point, 'X')), float(txt(point, 'Y'))


def set_xy(element, x_value, y_value, tag='Position'):
    point = ch(element, tag)
    setxt(point, 'X', fmt(x_value))
    setxt(point, 'Y', fmt(y_value))


def norm360(angle):
    angle = angle % 360.0
    if abs(angle - 360) < 1e-6 or abs(angle) < 1e-6:
        return 0.0
    return angle


def get_rot(element):
    value = txt(element, 'RotationZ')
    return float(value) if value else 0.0


def set_rot(element, degrees):
    degrees = norm360(degrees)
    rotation = ch(element, 'RotationZ')
    if abs(degrees) < 1e-9:
        if rotation is not None:
            element.remove(rotation)
        return
    if rotation is None:
        position = ch(element, 'Position')
        namespace = etree.QName(position).namespace
        tag = f'{{{namespace}}}RotationZ' if namespace else 'RotationZ'
        rotation = etree.Element(tag)
        position.addnext(rotation)
    rotation.text = fmt(degrees)


def rot(x_value, y_value, degrees):
    theta = math.radians(degrees)
    cosine, sine = math.cos(theta), math.sin(theta)
    return x_value * cosine - y_value * sine, x_value * sine + y_value * cosine


def natkey(name):
    return [int(part) if part.isdigit() else part for part in re.split(r'(\d+)', name or '')]


def name_before(left, right):
    try:
        return natkey(left) < natkey(right)
    except TypeError:
        return (left or '') < (right or '')


def features(component):
    for group_name in FEATURE_GROUPS:
        group = ch(component, group_name)
        if group is not None:
            for feature in group:
                yield feature


class Xform:
    """board = R(theta) * M * (scale * mash) + t. M flips Y when the mash is mirrored."""

    def __init__(self, theta, tx_value, ty_value, mirror, scale):
        self.theta = theta
        self.tx = tx_value
        self.ty = ty_value
        self.mirror = mirror
        self.scale = scale

    def pt(self, x_value, y_value):
        x_value, y_value = x_value * self.scale, y_value * self.scale
        if self.mirror:
            y_value = -y_value
        x_value, y_value = rot(x_value, y_value, self.theta)
        return x_value + self.tx, y_value + self.ty

    def ang(self, angle):
        signed = -angle if self.mirror else angle
        return norm360(self.theta + signed)


def fit(src, dst, mirror, scale):
    transformed = [(x_value * scale, (-y_value if mirror else y_value) * scale) for x_value, y_value in src]
    count = len(transformed)
    src_x = sum(point[0] for point in transformed) / count
    src_y = sum(point[1] for point in transformed) / count
    dst_x = sum(point[0] for point in dst) / count
    dst_y = sum(point[1] for point in dst) / count
    sxx = sum(
        (point[0] - src_x) * (target[0] - dst_x) + (point[1] - src_y) * (target[1] - dst_y)
        for point, target in zip(transformed, dst)
    )
    sxy = sum(
        (point[0] - src_x) * (target[1] - dst_y) - (point[1] - src_y) * (target[0] - dst_x)
        for point, target in zip(transformed, dst)
    )
    theta = math.degrees(math.atan2(sxy, sxx))
    snapped = round(theta / 90.0) * 90.0
    if abs(theta - snapped) < 0.05:
        theta = snapped
    theta = norm360(theta)
    rotated_x, rotated_y = rot(src_x, src_y, theta)
    transform = Xform(theta, dst_x - rotated_x, dst_y - rotated_y, mirror, scale)
    residual = max(
        math.hypot(transform.pt(*source)[0] - target[0], transform.pt(*source)[1] - target[1])
        for source, target in zip(src, dst)
    )
    return transform, residual


def board_points(board):
    fiducials = {}
    fiducial_parent = ch(board, 'Fiducials')
    if fiducial_parent is not None:
        for fiducial in fiducial_parent:
            name = txt(fiducial, 'Name')
            if name and ch(fiducial, 'RelativeLocation') is not None:
                fiducials[name] = get_xy(fiducial, 'RelativeLocation')
    components = {}
    children = ch(board, 'Children')
    if children is not None:
        for component in children:
            name = txt(component, 'Name')
            if name and not rules.is_fiducial(name):
                components[name] = component
    return fiducials, components


def _consider(candidates, src, dst, mash, components, label):
    if len(src) < 2:
        return
    common = [ref for ref in components if ref in mash]
    for scale in SCALES:
        for mirror in (False, True):
            transform, residual = fit(src, dst, mirror, scale)
            component_error = 0.0
            if common:
                component_error = statistics.median(
                    math.hypot(
                        transform.pt(*mash[ref][:2])[0] - get_xy(components[ref], 'RelativeLocation')[0],
                        transform.pt(*mash[ref][:2])[1] - get_xy(components[ref], 'RelativeLocation')[1],
                    )
                    for ref in common
                )
            candidates.append((residual + component_error, residual, transform, label))


def solve_transform(board, mash, fiducials):
    recipe_fiducials, components = board_points(board)
    candidates = []
    mash_by_name = {name.upper(): name for name in fiducials}
    matched = []
    for recipe_name, _point in recipe_fiducials.items():
        mash_name = mash_by_name.get(recipe_name.upper())
        if mash_name:
            matched.append((mash_name, recipe_name))
    if len(matched) >= 2:
        _consider(
            candidates,
            [fiducials[mash_name] for mash_name, _recipe_name in matched],
            [recipe_fiducials[recipe_name] for _mash_name, recipe_name in matched],
            mash,
            components,
            'fiducials',
        )
    else:
        mash_names = list(fiducials)
        recipe_names = list(recipe_fiducials)
        pair_count = min(len(mash_names), len(recipe_names))
        if 2 <= pair_count <= 5:
            for recipe_subset in combinations(recipe_names, pair_count):
                for mash_order in permutations(mash_names, pair_count):
                    _consider(
                        candidates,
                        [fiducials[name] for name in mash_order],
                        [recipe_fiducials[name] for name in recipe_subset],
                        mash,
                        components,
                        'fiducials',
                    )
    common = [ref for ref in components if ref in mash]
    if len(common) >= 2:
        _consider(
            candidates,
            [mash[ref][:2] for ref in common],
            [get_xy(components[ref], 'RelativeLocation') for ref in common],
            mash,
            components,
            'components',
        )
    if not candidates:
        raise ValueError(
            'Need at least 2 fiducials or 2 components that are already on the board '
            'to align the mash file.'
        )
    _score, residual, transform, label = min(candidates, key=lambda item: (item[0], item[1]))
    return transform, residual, label, len(common)


def calibrate_angles(components, mash, transform):
    per_package = {}
    mash_angles = set()
    recipe_angles = set()
    for ref, component in components.items():
        if ref not in mash:
            continue
        _mx, _my, mash_angle = mash[ref]
        mash_angles.add(norm360(mash_angle))
        recipe_angle = float(txt(component, 'RelativeRotation') or 0)
        recipe_angles.add(norm360(recipe_angle))
        offset = norm360(recipe_angle - transform.ang(mash_angle))
        package = txt(component, 'PackageName') or ''
        per_package.setdefault(package, []).append(round(offset, 3) % 360)
    if len(mash_angles) == 1 and len(recipe_angles) > 1:
        return None
    offsets = {}
    for package, values in per_package.items():
        offsets[package] = Counter(values).most_common(1)[0][0]
    return offsets


def make_template(component, board):
    template = copy.deepcopy(component)
    center_x, center_y = get_xy(component)
    total = get_rot(component)
    board_name = txt(board, 'Name') or ''
    ref = txt(component, 'Name') or ''
    for feature in features(template):
        feature_x, feature_y = get_xy(feature)
        local_x, local_y = rot(feature_x - center_x, feature_y - center_y, -total)
        set_xy(feature, local_x, local_y)
        set_rot(feature, get_rot(feature) - total)
    set_xy(template, 0, 0)
    set_rot(template, 0)
    set_xy(template, 0, 0, 'RelativeLocation')
    setxt(template, 'RelativeRotation', '0')
    for node in template.iter():
        if ln(node) in ('LogMessage', 'LogRecipeDataName') and node.text:
            node.text = (
                node.text
                .replace(f'Panel.{board_name}.{ref}', 'Panel.{BOARD}.{REF}')
                .replace(f'{board_name}.{ref}', '{BOARD}.{REF}')
            )
    return template


def place(template, old_part, board, ref, part_number, rel_x, rel_y, rel_rot, next_id, link_id, frame=None):
    component = copy.deepcopy(template)
    board_x, board_y = get_xy(board)
    board_rotation = get_rot(board)
    board_name = txt(board, 'Name') or ''
    mapper, shift_x, shift_y, angle_offset = frame or (_identity_xy, 0.0, 0.0, 0.0)
    # CAD stays as aligned. Absolute position and angle follow the parts already on this board.
    mapped_x, mapped_y = mapper(rel_x, rel_y)
    absolute_x, absolute_y = rot(mapped_x + shift_x, mapped_y + shift_y, board_rotation)
    absolute_x += board_x
    absolute_y += board_y
    total = norm360(rel_rot + board_rotation + angle_offset)
    setxt(component, 'Name', ref)
    setxt(component, 'PartNumber', part_number)
    setxt(component, 'TemplateName', part_number)
    component_id = next_id
    setxt(component, 'ID', str(next_id))
    next_id += 1
    setxt(component, 'LocationLinkID', str(link_id))
    set_xy(component, absolute_x, absolute_y)
    set_rot(component, total)
    set_xy(component, rel_x, rel_y, 'RelativeLocation')
    setxt(component, 'RelativeRotation', fmt(norm360(rel_rot)))
    prefix = f'Part\\{old_part}\\' if old_part else ''
    for feature in features(component):
        local_x, local_y = get_xy(feature)
        offset_x, offset_y = rot(local_x, local_y, total)
        set_xy(feature, absolute_x + offset_x, absolute_y + offset_y)
        set_rot(feature, get_rot(feature) + total)
        setxt(feature, 'ID', str(next_id))
        next_id += 1
        setxt(feature, 'LocationLinkID', '0')
        template_name = ch(feature, 'TemplateName')
        if template_name is not None and template_name.text and prefix and template_name.text.lower().startswith(prefix.lower()):
            template_name.text = f'Part\\{part_number}\\' + template_name.text[len(prefix):]
    fresh_ids = {str(value) for value in range(component_id, next_id)}
    for node in component.iter():
        if ln(node) == 'ID' and node.text and node.text not in fresh_ids:
            node.text = str(next_id)
            fresh_ids.add(node.text)
            next_id += 1
    own_link = ch(component, 'LocationLinkID')
    for node in component.iter():
        if ln(node) == 'LocationLinkID' and node is not own_link:
            node.text = '0'
    for node in component.iter():
        if ln(node) in ('LogMessage', 'LogRecipeDataName') and node.text:
            node.text = node.text.replace('{BOARD}', board_name).replace('{REF}', ref)
    return component, next_id, component_id


def variant_map(panel):
    mapping = {}
    if panel is None:
        return mapping
    for variant in panel.iter():
        if ln(variant) != 'Variant':
            continue
        variant_name = txt(variant, 'Name')
        excluded = ch(variant, 'ExcludedElements')
        if excluded is None:
            continue
        for item in excluded:
            component_id = txt(item, 'ComponentId')
            feature_name = txt(item, 'FeatureName')
            if component_id and feature_name and variant_name:
                mapping.setdefault(int(component_id), {}).setdefault(variant_name, []).append(feature_name)
    return mapping


def add_variant_items(panel, component_id, excluded_by_variant):
    if panel is None or not excluded_by_variant:
        return
    for variant in panel.iter():
        if ln(variant) != 'Variant' or txt(variant, 'Name') not in excluded_by_variant:
            continue
        excluded = ch(variant, 'ExcludedElements')
        if excluded is None or len(excluded) == 0:
            continue
        proto = excluded[0]
        for feature_name in excluded_by_variant[txt(variant, 'Name')]:
            item = copy.deepcopy(proto)
            setxt(item, 'ComponentId', str(component_id))
            setxt(item, 'FeatureName', feature_name)
            excluded.append(item)


def ensure_library(panel, library_name, key):
    if panel is None or not key:
        return False
    library = next((element for element in panel.iter() if ln(element) == library_name), None)
    if library is None:
        return False
    decorators = next((element for element in library.iter() if ln(element) == '_templatePropertyDecorators'), None)
    if decorators is None or len(decorators) == 0:
        return False
    existing = {txt(item, 'Key') for item in decorators}
    if key in existing:
        return False
    entry = copy.deepcopy(decorators[0])
    setxt(entry, 'Key', key)
    location = next((element for element in entry.iter() if ln(element) == 'TemplateLocation'), None)
    if location is None:
        return False
    location.text = 'Shared'
    decorators.append(entry)
    return True


def load_gzip_xml(path):
    with gzip.open(path, 'rb') as handle:
        return etree.fromstring(handle.read(), PARSER)


def save_gzip_xml(path, element, declaration):
    body = etree.tostring(element, encoding='utf-8')
    if declaration:
        body = b'<?xml version="1.0" encoding="utf-8"?>\n' + body
    with gzip.open(path, 'wb', compresslevel=9) as handle:
        handle.write(body)


def _float_or_none(value):
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def mash_coordinates(mash_data, mash_fiducials):
    coordinates = {}
    fiducials = dict(mash_fiducials or {})
    for ref, info in (mash_data or {}).items():
        if not isinstance(info, dict):
            continue
        x_value = _float_or_none(info.get('x'))
        y_value = _float_or_none(info.get('y'))
        if x_value is None or y_value is None:
            continue
        if rules.is_fiducial(ref, info.get('Type', '')):
            fiducials.setdefault(ref, (x_value, y_value))
            continue
        rotation = _float_or_none(info.get('rotation'))
        coordinates[ref] = (x_value, y_value, 0.0 if rotation is None else rotation)
    return coordinates, fiducials


def _board_size(board):
    width = _float_or_none(txt(board, 'BoardWidth'))
    height = _float_or_none(txt(board, 'BoardHeight'))
    return width, height


def _identity_xy(x_value, y_value):
    return x_value, y_value


# Ways a board can store CAD before its own origin and rotation are applied.
# The first one that the existing parts agree on is the one new parts use.
_CAD_MAPS = (
    ('as stored', _identity_xy),
    ('x flipped', lambda x_value, y_value: (-x_value, y_value)),
    ('y flipped', lambda x_value, y_value: (x_value, -y_value)),
    ('x and y flipped', lambda x_value, y_value: (-x_value, -y_value)),
    ('rotated 90', lambda x_value, y_value: (-y_value, x_value)),
    ('rotated 270', lambda x_value, y_value: (y_value, -x_value)),
)


def _poses(board, components):
    rotation = get_rot(board)
    origin_x, origin_y = get_xy(board)
    poses = []
    for name, component in components.items():
        if rules.is_fod(name, txt(component, 'PartNumber'), txt(component, 'PackageName')):
            continue
        if ch(component, 'RelativeLocation') is None or ch(component, 'Position') is None:
            continue
        rel_x, rel_y = get_xy(component, 'RelativeLocation')
        abs_x, abs_y = get_xy(component)
        local_x, local_y = rot(abs_x - origin_x, abs_y - origin_y, -rotation)
        rel_rot = float(txt(component, 'RelativeRotation') or 0)
        poses.append((rel_x, rel_y, local_x, local_y, rel_rot, get_rot(component)))
    return poses


def _board_cad_frame(board, components):
    """How this board turns CAD into absolute position, learned from its own parts.

    Each part stores both. The same shift, flip, or quarter-turn that lines those
    pairs up is applied to parts added later. Board width is not assumed.
    """
    poses = _poses(board, components)
    if not poses:
        return (_identity_xy, 0.0, 0.0, 0.0, 'as stored')
    best = None
    for index, (label, mapper) in enumerate(_CAD_MAPS):
        shifts = []
        for rel_x, rel_y, local_x, local_y, _rel_rot, _abs_rot in poses:
            mapped_x, mapped_y = mapper(rel_x, rel_y)
            shifts.append((local_x - mapped_x, local_y - mapped_y))
        shift_x = statistics.median(shift[0] for shift in shifts)
        shift_y = statistics.median(shift[1] for shift in shifts)
        spread = statistics.median(
            math.hypot(point[0] - shift_x, point[1] - shift_y) for point in shifts
        )
        if best is None or (spread, index) < (best[0], best[1]):
            best = (spread, index, label, mapper, shift_x, shift_y)
    spread, _index, label, mapper, shift_x, shift_y = best
    if spread > 1.0:
        return (_identity_xy, 0.0, 0.0, 0.0, 'disagrees')
    if abs(shift_x) < 1e-4:
        shift_x = 0.0
    if abs(shift_y) < 1e-4:
        shift_y = 0.0
    return (mapper, shift_x, shift_y, _learned_angle_offset(poses, get_rot(board)), label)


def _learned_angle_offset(poses, board_rotation):
    deltas = [
        round(norm360(abs_rot - rel_rot - board_rotation), 3) % 360
        for _rel_x, _rel_y, _local_x, _local_y, rel_rot, abs_rot in poses
    ]
    chosen, count = Counter(deltas).most_common(1)[0]
    if count * 2 <= len(deltas):
        return 0.0
    if min(chosen, 360.0 - chosen) < 0.05:
        return 0.0
    return chosen


def _inside_board(rel_x, rel_y, width, height, mirrored):
    """A mirrored board flips the coordinate system, so the same board also occupies the negative axes."""
    if width is None or height is None:
        return True
    if mirrored:
        return (-width - 1 <= rel_x <= width + 1) and (-height - 1 <= rel_y <= height + 1)
    return (-1 <= rel_x <= width + 1) and (-1 <= rel_y <= height + 1)


def _collect_ids(elements):
    ids = []
    links = []
    for element in elements:
        if element is None:
            continue
        for node in element.iter():
            if ln(node) == 'ID' and node.text:
                try:
                    ids.append(int(node.text))
                except ValueError:
                    continue
            elif ln(node) == 'LocationLinkID' and node.text:
                try:
                    links.append(int(node.text))
                except ValueError:
                    continue
    return ids, links


def _insert_component(children, component, ref):
    after = [child for child in children if name_before(txt(child, 'Name'), ref)]
    if after:
        after[-1].addnext(component)
    else:
        children.insert(0, component)


class AddMissingComponentsRepository:

    def add(self, extract_path, mash_data, mash_fiducials, refs_to_add):
        lines = []
        part_numbers = []
        coordinates, fiducials = mash_coordinates(mash_data, mash_fiducials)
        board_paths = [
            os.path.join(extract_path, name)
            for name in os.listdir(extract_path)
            if name.endswith('.board')
        ]
        if not board_paths:
            raise ValueError('The recipe has no board file to add components to.')
        boards = [(path, load_gzip_xml(path)) for path in board_paths]
        boards.sort(key=lambda item: int(txt(item[1], 'ID') or 0))
        panel_path = os.path.join(extract_path, 'Panel')
        panel = load_gzip_xml(panel_path) if os.path.isfile(panel_path) else None
        first_board = boards[0][1]
        transform, residual, label, shared_count = solve_transform(first_board, coordinates, fiducials)
        lines.append(
            f'Alignment ({label}): mirror={"yes" if transform.mirror else "no"}, '
            f'rotation={transform.theta:.4f} deg, '
            f'offset=({transform.tx:.4f}, {transform.ty:.4f}), '
            f'scale={transform.scale:g}, max residual={residual:.4f} mm'
        )
        if residual > 0.1:
            lines.append(
                'WARNING: alignment residual is above 0.1 mm. '
                'Check fiducials, units, and that the mash file matches this board.'
            )
        if label == 'fiducials' and shared_count == 0 and len(fiducials) < 3:
            lines.append('WARNING: only 2 fiducials and no shared components, so the mirror was not checked.')
        _fiducial_points, first_components = board_points(first_board)
        offsets = calibrate_angles(first_components, coordinates, transform)
        if offsets is None:
            lines.append(
                'WARNING: the mash rotation column does not distinguish component angles. '
                'New parts were placed at 0 degrees where a package offset could not be learned.'
            )
        templates = {}
        existing_names = set()
        last_template = None
        exclusions = variant_map(panel)
        for _path, board in boards:
            _points, board_components = board_points(board)
            for ref, component in board_components.items():
                existing_names.add(ref)
                part_number = txt(component, 'PartNumber')
                package_name = txt(component, 'PackageName') or ''
                if not part_number or rules.is_fod(ref, part_number, package_name):
                    continue
                key = part_number.strip().casefold()
                if key not in templates:
                    component_id = txt(component, 'ID')
                    templates[key] = {
                        'template': make_template(component, board),
                        'part': part_number,
                        'package': package_name,
                        'source_ref': ref,
                        'excluded': exclusions.get(int(component_id), {}) if component_id else {},
                    }
                if board is first_board:
                    last_template = templates[key]
        board_frames = {}
        for _path, board in boards:
            _points, board_components = board_points(board)
            mapper, shift_x, shift_y, angle_offset, label = _board_cad_frame(board, board_components)
            board_frames[id(board)] = (mapper, shift_x, shift_y, angle_offset)
            board_name = txt(board, 'Name')
            if label == 'disagrees':
                lines.append(
                    f'Board {board_name}: existing parts do not share one CAD-to-absolute placement, '
                    'so new parts use the board origin only.'
                )
            elif label != 'as stored' or abs(shift_x) > 0.01 or abs(shift_y) > 0.01 or angle_offset:
                lines.append(
                    f'Board {board_name}: existing parts place {label} CAD at absolute '
                    f'shift ({fmt(shift_x)}, {fmt(shift_y)}) and angle offset {fmt(angle_offset)}'
                )
        ids, links = _collect_ids([board for _path, board in boards] + [panel])
        next_id = (max(ids) if ids else 0) + 1
        next_link = (max(links) if links else 0) + 1
        width, height = _board_size(first_board)
        added = False
        for ref in refs_to_add:
            info = mash_data.get(ref) if isinstance(mash_data, dict) else None
            info = info or {}
            if rules.is_fiducial(ref, info.get('Type', '')) or rules.is_blocked_part(info.get('mount', ''), info.get('Type', '')):
                lines.append(f'Skipped {ref}: {rules.skip_reason(ref, info.get("mount", ""), info.get("Type", ""))}')
                continue
            if ref not in coordinates:
                lines.append(f'Skipped {ref}: not found in the mash file')
                continue
            if ref in existing_names:
                lines.append(f'Skipped {ref}: already in the recipe')
                continue
            part_number = rules.cell_text(info.get('part'))
            if not part_number or part_number.lower() == 'empty':
                lines.append(f'Skipped {ref}: no part number in the mash file')
                continue
            template_info = templates.get(part_number.casefold())
            if template_info is not None and rules.is_fod(
                template_info['source_ref'], template_info['part'], template_info['package']
            ):
                template_info = None
            used_last_template = False
            if template_info is None:
                if last_template is None:
                    lines.append(
                        f'Skipped {ref}: part {part_number} is not in the recipe yet, so there is no template to copy'
                    )
                    continue
                template_info = last_template
                used_last_template = True
            mash_x, mash_y, mash_angle = coordinates[ref]
            rel_x, rel_y = transform.pt(mash_x, mash_y)
            rel_x, rel_y = round(rel_x, 4), round(rel_y, 4)
            if not _inside_board(rel_x, rel_y, width, height, transform.mirror):
                lines.append(f'Skipped {ref}: lands at ({rel_x}, {rel_y}), outside the board ({width:.2f} x {height:.2f} mm)')
                continue
            package = template_info['package']
            if offsets is None:
                rel_rot = 0.0
            else:
                offset = offsets.get(package)
                if offset is None:
                    offset = Counter(offsets.values()).most_common(1)[0][0] if offsets else 0.0
                    lines.append(
                        f'WARNING {ref}: package {package or "(none)"} is new on this board, '
                        f'using angle offset {offset:g}'
                    )
                rel_rot = norm360(transform.ang(mash_angle) + offset)
            template_note = ''
            if used_last_template:
                template_note = f', using last template {template_info["source_ref"]} ({template_info["part"]})'
            lines.append(
                f'{ref}: PN {part_number}, package {package}{template_note}, '
                f'mash ({mash_x:g}, {mash_y:g}, {mash_angle:g}) -> board ({rel_x:g}, {rel_y:g}) rot {rel_rot:g}'
            )
            for _path, board in boards:
                children = ch(board, 'Children')
                if children is None:
                    raise ValueError(f'Board {txt(board, "Name")} has no component list.')
                component, next_id, component_id = place(
                    template_info['template'],
                    template_info['part'],
                    board,
                    ref,
                    part_number,
                    rel_x,
                    rel_y,
                    rel_rot,
                    next_id,
                    next_link,
                    board_frames.get(id(board)),
                )
                _insert_component(children, component, ref)
                add_variant_items(panel, component_id, template_info['excluded'])
            next_link += 1
            if ensure_library(panel, 'PartLibrary', part_number):
                lines.append(f'Added {part_number} to the part library as Shared.')
            if package and ensure_library(panel, 'PackageLibrary', package):
                lines.append(f'Added {package} to the package library as Shared.')
            part_numbers.append(part_number)
            existing_names.add(ref)
            last_template = template_info
            added = True
        if added:
            for path, board in boards:
                save_gzip_xml(path, board, declaration=False)
            if panel is not None and os.path.isfile(panel_path):
                save_gzip_xml(panel_path, panel, declaration=True)
        if not part_numbers and not any(line.startswith('Skipped') or line.startswith('WARNING') for line in lines):
            lines.append('No components to add.')
        return {'lines': lines, 'part_numbers': part_numbers}
