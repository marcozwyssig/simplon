"""The page with the levels in front of a run's report (si#450)."""
from __future__ import annotations

import base64
import json

from simplon.manifest import testlevels
from simplon.tasks import testoverview
from simplon.tasks.runreport import Entry
from simplon.tasks.testoverview import FAILED, NOT_RUN, PASSED, STARTED, Line

PRICE = Entry("price", "price", ("unit",), ("functional",))
SHOP = Entry("test-shop", "shop", ("system", "acceptance"), ("functional", "security"))
IMAGE = Entry("test-image", "image", ("component",), ("security",), counts=False)
RAN = [Line("price", PASSED, "passed (12 tests, 0 red)", "price", 12, 0, 3.14, "price"),
       Line("shop", FAILED, "failed (rc 1) (5 tests, 2 red)", "test-shop", 5, 2, 95.0, "shop"),
       Line("image", PASSED, "passed", "test-image", seconds=0.5, group="image")]


def test_the_five_levels_are_always_there_in_their_order():
    # act
    found = testoverview.levels([], [])

    # assert
    assert [level.name for level in found] == list(testlevels.LEVELS)
    assert {level.without for level in found} == {("this product has no test of this level",)}


def test_a_level_without_a_result_says_why():
    # arrange: a test of each reason
    lines = [Line("price", NOT_RUN, "not in this workflow", "price"),
             Line("shop", STARTED, "started, and did not end", "test-shop")]

    # act
    unit, component, integration, system, _ = testoverview.levels(lines, (PRICE, SHOP))

    # assert
    assert unit.rows == () and unit.without == ("NOT RUN, not in this workflow: price",)
    assert component.without == integration.without == (testoverview.NO_TEST,)
    assert {row.line.said for row in system.rows} == {"started, and did not end"} and system.without == ()


def test_the_tests_of_one_reason_share_a_sentence_beside_what_ran():
    # arrange
    others = [Entry(name, name, ("unit",), ("functional",)) for name in ("a", "b", "c")]
    lines = [RAN[0], Line("a", NOT_RUN, "x", "a"), Line("b", NOT_RUN, "y", "b"), Line("c", NOT_RUN, "x", "c")]

    # act
    unit = testoverview.levels(lines, (PRICE, *others))[0]

    # assert
    assert [row.line.heading for row in unit.rows] == ["price"]
    assert unit.without == ("NOT RUN, x: a, c", "NOT RUN, y: b")


def test_a_test_of_several_levels_stands_under_each_and_counts_once():
    # act
    system, acceptance = testoverview.levels(RAN, (PRICE, SHOP, IMAGE))[3:]
    said = testoverview.markdown(RAN, (PRICE, SHOP, IMAGE))

    # assert
    assert [(row.type, row.beside) for row in system.rows] == [("functional", ("acceptance", "security")),
                                                               ("security", ("acceptance", "functional"))]
    assert [row.type for row in acceptance.rows] == ["functional", "security"]
    assert said.count("the same test as under") == 4
    assert "3 test objects ran (2 passed, 1 FAILED), 17 tests in them, 2 of those red." in said


def test_the_table_of_a_runs_page():
    # act
    said = testoverview.markdown(RAN, (PRICE, SHOP, IMAGE))

    # assert
    assert "| Level | Type | Test object | Result | Tests | Time |" in said
    assert "| **unit** | functional | price | passed | 12 | 3.1 s |" in said
    assert "| **component** | security | image | passed | one check | 0.5 s |" in said
    assert "| **integration** | | | this product has no test of this level | | |" in said
    assert "FAILED: failed (rc 1) (5 tests, 2 red) | 5, 2 red | 1 min 35 s |" in said


def test_an_advisory_test_that_failed_says_so_wherever_it_stands():
    # arrange
    lines = [RAN[0], RAN[1]._replace(advisory=True), Line("image", FAILED, "failed (rc 1)", "test-image"),
             Line("gone", STARTED, "started, and did not end", "gone", advisory=True)]

    # act
    said, page = testoverview.markdown(lines, (PRICE, SHOP, IMAGE)), testoverview.html(lines, (PRICE, SHOP, IMAGE), title="T")

    # assert: a test whose red stops the run says nothing of it, and one that passed neither
    for text in (said, page):
        assert "FAILED (advisory): failed (rc 1) (5 tests, 2 red)" in text and "FAILED: failed (rc 1)" in text
        assert "NO RESULT (advisory): started, and did not end" in text
        assert "3 test objects ran (1 passed, 1 FAILED, 1 FAILED (advisory)), 1 left NO RESULT, 17 tests in them" in text
    assert "passed (advisory)" not in testoverview.markdown([RAN[0]._replace(advisory=True)], (PRICE,))


def test_a_test_without_a_result_is_not_counted_as_one_that_ran():
    line = Line("price", STARTED, "no results arrived", "price")
    assert testoverview.total([line]) == "0 test objects ran, 1 left NO RESULT, 0 tests in them, 0 of those red"


def test_a_pipe_in_a_name_stays_in_its_cell():
    assert "| a/b |" in testoverview.markdown([Line("a|b", PASSED, "passed", "price", 1, 0, 1.0)], (PRICE,))


def test_a_test_whose_count_nobody_knows_is_not_called_one_check():
    line = Line("price", STARTED, "passed, and left no results", "price")
    assert "| NO RESULT: passed, and left no results | not known | not known |" in testoverview.markdown([line], (PRICE,))


def test_a_result_of_no_declared_test_is_not_dropped():
    line = Line("gone", PASSED, "passed", "gone", 3, 0, 1.0)
    assert "| | | gone | passed | 3 | 1.0 s |" in testoverview.markdown([line], (PRICE,))
    assert "no test of the manifest" in testoverview.html([line], (PRICE,), title="T")


def test_the_page_links_each_test_into_the_allure_file():
    # act
    page = testoverview.html(RAN, (PRICE, SHOP, IMAGE), title="Tests of <demo>", allure="allure-1.html", groups={"price": "abc"})

    # assert: its own group where the id is known, the file where it is not
    assert '<a href="allure-1.html#suites/abc">price</a>' in page
    assert '<a href="allure-1.html">image</a>' in page
    assert "Tests of &lt;demo&gt;" in page and "<demo>" not in page


def test_the_page_without_an_allure_file_says_so_and_links_nowhere():
    page = testoverview.html(RAN, (PRICE, SHOP, IMAGE), title="T")
    assert "There is no Allure report beside this page" in page and "<a " not in page


def test_the_ids_of_the_groups_are_read_from_the_report():
    # arrange
    tree = {"uid": "root", "name": "suites", "children": [{"name": "price", "uid": "abc", "children": []}]}
    text = f"x d('data/suites.json','{base64.b64encode(json.dumps(tree).encode()).decode()}') y"

    # act / assert
    assert testoverview.groups_of(text) == {"price": "abc"}
    assert testoverview.groups_of("nothing") == {} == testoverview.groups_of("d('data/suites.json','e30=')")
