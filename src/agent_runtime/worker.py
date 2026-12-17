"""Long-running worker: load config, start the engine, serve tasks until stopped."""

from __future__ import annotations

from agent_runtime import config, engine


def main() -> None:
    cfg = config.load(config.config_dir())
    eng = engine.create(cfg, config.database_url())
    engine.serve(eng, ready=lambda: print("worker ready", flush=True))


if __name__ == "__main__":
    main()
