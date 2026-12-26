from types import SimpleNamespace
from unittest.mock import Mock
import threading
import time

from friday.agents.research_queue import BackgroundResearchQueue


def wait_until(fn):
    deadline = time.monotonic() + 4
    while time.monotonic() < deadline:
        if fn():
            return
        time.sleep(0.02)
    assert fn(), "background task did not reach expected state"


def setup(tmp_path, denied=None, permitted=True, path=None):
    governor = Mock()
    governor.denial.return_value = denied
    agent = Mock()
    agent.research.return_value = SimpleNamespace(
        success=True, results=[SimpleNamespace(title="Official docs", url="https://example.invalid/docs")])
    queue = BackgroundResearchQueue(path or tmp_path / "jobs.db", governor,
                                    lambda: agent, lambda: permitted, retry_seconds=0.1)
    return queue, governor, agent


def test_queued_work_does_not_run_until_resources_allow(tmp_path):
    worker, governor, agent = setup(tmp_path, denied="gaming mode")
    try:
        assert "task 1 queued" in worker.command("Research Python APIs in the background")
        assert "queued" in worker.status()
        agent.research.assert_not_called()
        governor.denial.return_value = None
        wait_until(lambda: "completed" in worker.status())
        agent.research.assert_called_once_with("search for Python APIs")
        assert "https://example.invalid/docs" in worker.command("background result 1")
    finally:
        worker.close()
    reopened, _, agent2 = setup(tmp_path)
    assert "completed" in reopened.status()
    agent2.research.assert_not_called()
    reopened.close()


def test_pause_cancel_and_explicit_resume_persist(tmp_path):
    worker, _, agent = setup(tmp_path)
    worker.command("pause background tasks")
    worker.enqueue("one query")
    worker.enqueue("another query")
    assert "cancelled" in worker.command("cancel background task 1")
    agent.research.assert_not_called()
    worker.command("resume background tasks")
    wait_until(lambda: "2: completed" in worker.status())
    agent.research.assert_called_once_with("search for another query")
    worker.close()


def test_disabled_permissions_and_unrelated_utterances_do_not_queue(tmp_path):
    worker, _, agent = setup(tmp_path, permitted=False)
    assert worker.command("tell me a joke") is None
    assert worker.command("result 1") is None
    assert "disabled" in worker.enqueue("private task")
    assert not worker.path.exists()
    agent.research.assert_not_called()
    worker.close()


def test_running_cancel_discards_result(tmp_path):
    worker, _, agent = setup(tmp_path)
    entered, release = threading.Event(), threading.Event()
    response = agent.research.return_value
    def slow(query):
        entered.set()
        assert release.wait(3)
        return response
    agent.research.side_effect = slow
    try:
        worker.enqueue("test")
        assert entered.wait(2)
        assert "discarded" in worker.cancel(1)
        release.set()
        wait_until(lambda: "cancelled" in worker.status())
        assert "https://" not in worker.result(1)
    finally:
        release.set()
        worker.close()


def test_shared_db_admits_one_running_job(tmp_path):
    a, _, agent_a = setup(tmp_path)
    b, _, agent_b = setup(tmp_path)
    entered, release = threading.Event(), threading.Event()
    response = agent_a.research.return_value
    def slow(query):
        entered.set()
        assert release.wait(3)
        return response
    agent_a.research.side_effect = slow
    try:
        a.enqueue("first")
        assert entered.wait(2)
        b.enqueue("second")
        assert "2: queued" in b.status()
        agent_b.research.assert_not_called()
        release.set()
        wait_until(lambda: "2: completed" in b.status())
        assert agent_a.research.call_count + agent_b.research.call_count == 2
    finally:
        release.set()
        a.close()
        b.close()


def test_background_request_routes_without_llm_or_synchronous_research(tmp_path):
    from friday.core.conversation import ConversationManager
    worker, governor, agent = setup(tmp_path, denied="gaming")
    reasoner = Mock()
    cm = ConversationManager(reasoner=reasoner, background_queue=worker)
    try:
        cm.start_session()
        text, keep = cm.handle_transcript("research Python APIs in the background")
        assert keep and "queued" in text
        reasoner.request.assert_not_called()
        agent.research.assert_not_called()
    finally:
        worker.close()
