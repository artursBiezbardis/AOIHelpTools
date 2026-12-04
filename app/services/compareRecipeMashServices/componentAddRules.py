import re


FIDUCIAL_NAME = re.compile(r'^(FM|FID|FIDUCIAL)\d*$', re.I)
BLOCKED_TYPES = {'tht', 'hmt'}
UNMOUNTED = {'no', 'nm', 'dnp', 'n'}
FIDUCIAL_TYPES = {'fid', 'fiducial', 'fm'}
VALIDATED_BANNER = 'All components validated!!'


def cell_text(value):
    if value is None:
        return ''
    return str(value).strip()


def is_fod(name, part_number='', package=''):
    for value in (name, part_number, package):
        if 'fod' in cell_text(value).lower():
            return True
    return False


def is_fiducial(name, kind=''):
    kind_text = cell_text(kind).lower()
    if FIDUCIAL_NAME.match(cell_text(name)):
        return True
    if kind_text in FIDUCIAL_TYPES or 'fiducial' in kind_text:
        return True
    return False


def is_blocked_part(mount, kind):
    mount_text = cell_text(mount).lower()
    kind_text = cell_text(kind).lower()
    if kind_text in BLOCKED_TYPES or mount_text in BLOCKED_TYPES:
        return True
    if mount_text in UNMOUNTED:
        return True
    return False


def skip_reason(name, mount, kind):
    if is_fiducial(name, kind):
        return 'fiducials are not added'
    kind_text = cell_text(kind)
    mount_text = cell_text(mount)
    if kind_text.lower() in BLOCKED_TYPES or mount_text.lower() in BLOCKED_TYPES:
        label = kind_text or mount_text
        return f'{label} parts are not added'
    if mount_text.lower() in UNMOUNTED:
        return 'not mounted'
    return 'not added'


def is_banner_row(row):
    return bool(row) and row[0] == VALIDATED_BANNER


def is_missing_from_recipe(row):
    if not row or len(row) < 3 or is_banner_row(row):
        return False
    return cell_text(row[1]).lower() == 'empty' and cell_text(row[2]).lower() != 'empty'


def is_addable_row(row):
    if not is_missing_from_recipe(row) or len(row) < 5:
        return False
    return not is_fiducial(row[0], row[4]) and not is_blocked_part(row[3], row[4])
