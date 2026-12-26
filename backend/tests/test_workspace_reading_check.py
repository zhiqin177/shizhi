"""Only the existing synthetic fixture can supply a model or account in these tests."""

import pytest
from test_workspace_proof import fake as fake


def test_reading_checkpoint_needs_previous_checks_and_preserves_all_three_files(fake):
    run, seen = fake
    with pytest.raises(RuntimeError):
        run.once(reading=True)
    with pytest.raises(RuntimeError):
        run.once(catalog=True, reading=True)
    assert not seen.calls and not seen.probes
    run.once()
    with pytest.raises(RuntimeError):
        run.once(reading=True)
    assert seen.calls == seen.probes == 1
    run.once(catalog=True)
    catalog = run.COMPARISON.with_name("阶段2-6清单复核问答对照.md")
    reading = run.COMPARISON.with_name("阶段2-6项目研读复核问答对照.md")
    run.COMPARISON.write_text("保留首次评分")
    catalog.write_text("保留清单评分")
    result = run.once(reading=True)
    assert reading.exists() and len(result.examples) == 5
    reading.write_text("保留研读评分")
    assert result == run.replay(export=True)
    assert run.COMPARISON.read_text() == "保留首次评分"
    assert catalog.read_text() == "保留清单评分"
    assert reading.read_text() == "保留研读评分"
    with pytest.raises(RuntimeError):
        run.once(reading=True)
    assert seen.calls == seen.probes == len(seen.records) == 3
    assert not run.EVIDENCE.exists()


def test_reading_checkpoint_never_retries_a_failed_call(fake):
    run, seen = fake
    run.once()
    previous = run.once(catalog=True)
    seen.reply = TimeoutError("mock transport")
    with pytest.raises(TimeoutError):
        run.once(reading=True)
    with pytest.raises(RuntimeError):
        run.once(reading=True)
    assert run.replay(export=True) == previous
    assert not run.COMPARISON.with_name("阶段2-6项目研读复核问答对照.md").exists()
    assert seen.calls == seen.probes == len(seen.records) == 3
    assert not run.EVIDENCE.exists()


def test_excerpt_revision_after_reading_rechecks_only_the_fixed_questions_once(fake):
    run, seen = fake
    run.once()
    run.once(catalog=True)
    with pytest.raises(RuntimeError):
        run.once(preview=True)
    run.once(reading=True)
    with pytest.raises(RuntimeError):
        run.once(reading=True, preview=True)
    previous = run.COMPARISON.with_name("阶段2-6项目研读复核问答对照.md")
    previous.write_text("已有评分")
    view = run.once(preview=True)
    assert previous.read_text() == "已有评分"
    assert run.COMPARISON.with_name("阶段2-6正文预览复核问答对照.md").is_file()
    assert len(view.examples) == 5 and run.replay(export=True) == view
    with pytest.raises(RuntimeError):
        run.once(preview=True)
    assert seen.calls == seen.probes == len(seen.records) == 4
