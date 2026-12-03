import unittest

from app.repositories.compareRecipeMashRepository.updateBoardComponentsFromMashRepository import (
    UpdateRecipeBoardComponentsFromMashRepository,
)


def component(name, x, y):
    return {
        'a:Name': name,
        'RelativeLocation': {'a:X': str(x), 'a:Y': str(y)},
    }


def fod(name, x, y, width, height):
    element = component(name, x, y)
    element['FODs'] = {
        'a:FOD': {'a:Shape': {'Height': str(height), 'Base': str(width)}},
    }
    return element


def board(*elements, removed):
    element_list = list(elements)
    return {
        'data': {'Board': {'Children': {'a:Element': element_list}}},
        'removed_components': removed,
    }, element_list


class RemoveFodsTest(unittest.TestCase):
    def test_fod_covering_several_removed_components_is_removed_once(self):
        fod_element = fod('FOD_GROUP', 0, 0, 10, 10)
        kept = component('R1', 30, 30)
        data, elements = board(
            fod_element,
            kept,
            removed={
                'C1': component('C1', 1, 1),
                'C2': component('C2', -1, 2),
            },
        )

        UpdateRecipeBoardComponentsFromMashRepository.remove_fods(data)

        self.assertEqual(elements, [kept])

    def test_fod_outside_removed_components_stays(self):
        fod_element = fod('FOD_OTHER', 100, 100, 4, 4)
        kept = component('R1', 30, 30)
        data, elements = board(
            fod_element,
            kept,
            removed={'C1': component('C1', 1, 1)},
        )

        UpdateRecipeBoardComponentsFromMashRepository.remove_fods(data)

        self.assertEqual(elements, [fod_element, kept])

    def test_without_removed_components_leaves_the_board_unchanged(self):
        fod_element = fod('FOD_GROUP', 0, 0, 10, 10)
        elements = [fod_element]
        data = {'data': {'Board': {'Children': {'a:Element': elements}}}}

        UpdateRecipeBoardComponentsFromMashRepository.remove_fods(data)

        self.assertEqual(elements, [fod_element])
