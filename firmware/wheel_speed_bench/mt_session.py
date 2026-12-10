"""One serial connection for the MT6701 supervised wheel-speed bench."""
import argparse
import json

if __package__:
    from .bench_session import Session, SessionError, JsonLog, fields, number, require, run
    from .mt_speed import summarize
else:  # Also support the standalone script copied to the bench computer.
    from bench_session import Session, SessionError, JsonLog, fields, number, require, run
    from mt_speed import summarize


class MtSession(Session):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.samples = []
        self.health = None

    def handle_user(self, line):
        if line == "GO" and (self.health is None or self.clock() - self.health[0] > .6
                             or self.health[1].get("still") != "1"):
            raise SessionError("MT6701 has no recent stationary baseline")
        super().handle_user(line)

    def receive(self, line):
        tag = line.split(maxsplit=1)[0] if line else ""
        if tag == "BENCH_STATUS":
            require(fields(line), "sensor", {"MT6701"})
        if tag not in {"MT_HEALTH", "MT_SHOT_RESULT", "MT_SAMPLE", "MT_CAPTURE_END"}:
            return super().receive(line)
        self.log.write("rx", line)
        self.check_deadline()
        data = fields(line)
        if tag == "MT_HEALTH":
            self.health = (self.clock(), data)
        elif tag == "MT_SHOT_RESULT":
            if not self.shot_sent or self.shot_result is not None:
                raise SessionError("Unexpected MT shot result")
            for key, value in (("pass", "1"), ("rises", "40"), ("falls", "40"),
                               ("bad", "0"), ("idle_low", "1")):
                require(data, key, {value})
            number(data, "samples")
            number(data, "errors")
            self.shot_result = data
            self._maybe_finish()
        elif tag == "MT_SAMPLE":
            if not self.shot_sent or self.capture_end is not None:
                raise SessionError("Sample outside capture window")
            row = {key: number(data, key) for key in ("index", "t_us", "duration_us", "error")}
            try:
                row["raw"] = int(data["raw"])
            except (KeyError, ValueError) as exc:
                raise SessionError("Malformed angle") from exc
            if row["index"] != len(self.samples):
                raise SessionError("Missing or repeated MT sample")
            self.samples.append(row)
        else:
            if not self.shot_sent or self.capture_end is not None:
                raise SessionError("Unexpected MT capture end")
            for key in ("samples", "errors", "overflow"):
                number(data, key)
            self.capture_end = data
            self._maybe_finish()

    def _maybe_finish(self):
        if not self.done_status or self.shot_result is None or self.capture_end is None:
            return
        if number(self.capture_end, "samples") != len(self.samples):
            raise SessionError("Capture length mismatch")
        if number(self.shot_result, "samples") > len(self.samples):
            raise SessionError("Capture length decreased")
        errors = number(self.capture_end, "errors")
        if sum(bool(s["error"]) for s in self.samples) != errors:
            raise SessionError("Error count mismatch")
        result = summarize(self.samples, errors, number(self.capture_end, "overflow"))
        self.stage = "COMPLETE"
        self.log.write("event", "MT_WHEEL_SPEED", **result)
        self.announce("MT_WHEEL_SPEED " + json.dumps(result))
        self.announce("CAPTURE_COMPLETE. Switch ESC off.")


def main():
    import serial
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", default="/dev/ttyACM0")
    parser.add_argument("--log", required=True)
    args = parser.parse_args()
    with open(args.log, "x", encoding="utf8") as stream:
        log = JsonLog(stream)
        with serial.Serial(port=None, baudrate=115200, timeout=.1, write_timeout=.5) as port:
            port.port = args.port
            port.dtr = port.rts = False
            port.open()
            return run(port, log, session_factory=MtSession)


if __name__ == "__main__":
    raise SystemExit(main())
