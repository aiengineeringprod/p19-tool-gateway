from eval.run_eval import run_scenarios


async def test_versioned_regression_scenarios_all_pass():
    results = await run_scenarios()
    failing = [result for result in results if not result["passed"]]
    assert len(results) >= 10
    assert failing == [], failing
