from idler.config import JobSpec
from idler.store import Store


def spec(**kwargs):
    return JobSpec(node="pc", model="m", prompt="hi", **kwargs)


def test_add_and_get_round_trip():
    store = Store()
    job = store.add(spec(), now=100)
    assert job.state == "queued"
    assert store.get(job.id).spec.prompt == "hi"
    assert store.get("missing") is None


def test_queue_orders_by_priority_then_age():
    store = Store()
    low = store.add(spec(), now=1)
    high = store.add(spec(priority=5), now=2)
    later = store.add(spec(), now=3)
    assert [j.id for j in store.queued(10)] == [high.id, low.id, later.id]


def test_queue_hides_jobs_waiting_for_retry():
    store = Store()
    job = store.add(spec(), now=1)
    store.start(job.id, "pc", "m", 2)
    store.requeue(job.id, not_before=50, error="boom")
    assert store.queued(10) == []
    assert store.queued(50)[0].error == "boom"


def test_start_only_claims_queued_jobs():
    store = Store()
    job = store.add(spec(), now=1)
    assert store.start(job.id, "pc", "m", 2)
    assert not store.start(job.id, "pc", "m", 3)
    assert store.get(job.id).attempts == 1


def test_refunded_requeue_does_not_count_attempt():
    store = Store()
    job = store.add(spec(), now=1)
    store.start(job.id, "pc", "m", 2)
    store.requeue(job.id, not_before=2, refund=True)
    assert store.get(job.id).attempts == 0


def test_finish_stores_result_and_is_final():
    store = Store()
    job = store.add(spec(), now=1)
    store.start(job.id, "pc", "m", 2)
    assert store.finish(job.id, "done", 3, result="ok", response={"a": 1})
    assert not store.finish(job.id, "failed", 4, error="late")
    done = store.get(job.id)
    assert (done.state, done.result, done.response) == ("done", "ok", {"a": 1})


def test_recover_requeues_running_jobs():
    store = Store()
    job = store.add(spec(), now=1)
    store.start(job.id, "pc", "m", 2)
    assert store.recover(5) == 1
    recovered = store.get(job.id)
    assert (recovered.state, recovered.attempts) == ("queued", 0)


def test_jobs_survive_reopen(tmp_path):
    path = str(tmp_path / "idler.db")
    first = Store(path)
    job = first.add(spec(), now=1)
    first.close()
    assert Store(path).get(job.id).state == "queued"


def test_schedules():
    store = Store()
    kept = store.add_schedule("0 2 * * *", spec(), next_run=100)
    store.add_schedule("0 3 * * *", spec(), next_run=200, source="config")
    assert [s.id for s in store.due_schedules(150)] == [kept.id]
    store.set_next_run(kept.id, 500)
    assert store.due_schedules(150) == []
    store.clear_config_schedules()
    assert [s.id for s in store.schedules()] == [kept.id]
    assert store.delete_schedule(kept.id)
    assert not store.delete_schedule(kept.id)
