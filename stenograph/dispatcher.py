"""GUI-thread admission control for local inference. Recording itself stays independent."""
from time import monotonic


class ModelDispatcher:
    def __init__(self):
        self.jobs = {}

    def admit(self, name):
        self.jobs = {k: v for k, v in self.jobs.items() if v.isRunning()}
        if self.jobs:
            current = next(iter(self.jobs))
            return f"Сейчас выполняется {current}. Дождитесь окончания и повторите: {name}."
        return ""

    def start(self, name, job):
        problem = self.admit(name)
        if problem:
            raise RuntimeError(problem)
        self.jobs[name] = job
        job.start()


class SpeechIdle:
    def __init__(self, timeout=2):
        self.timeout = timeout
        self.since = None

    def expired(self, active):
        if active:
            self.since = None
            return False
        if self.since is None:
            self.since = monotonic()
        return monotonic()-self.since >= self.timeout
