"""A 维护入口。环境始终是模拟战场，推理可选 mock 或 DeepSeek。"""

import argparse
import json
from pathlib import Path
from uuid import uuid4

import yaml

from agents.budget import Budget, ledger_path
from agents.coordinator import Coordinator
from agents.deepseek_client import APIError, DeepSeek
from agents.roles import Simulated
from environment.capture import DemoCamera
from environment.controller import DemoController
from evaluation.logger import RunLog
from evolution.population import load_policy
from ports import Camera, Controller, Planner, Vision
from vision.analyzer import DemoVision

ROOT = Path(__file__).resolve().parent


def run_demo(group, run_id, root=ROOT / "runs" / "demo", *, backend="mock", client=None):
    cfg = yaml.safe_load((ROOT / "config.yaml").read_text(encoding="utf-8"))
    spec, skills = load_policy(group, cfg["groups"][group])
    if client is None:
        if backend == "deepseek":
            client = DeepSeek(cfg["model"], cfg["timeout_seconds"])
            client.preflight()
        elif backend == "mock":
            client = Simulated()
        else:
            raise ValueError("未知推理后端")
    log = RunLog(root, run_id)
    policy = log.emit("policy", **spec)
    camera = DemoCamera()
    return play_demo(
        log,
        policy,
        skills,
        camera,
        DemoVision(),
        Coordinator(log.folder, client, cfg["board"], cfg["timeout_seconds"]),
        DemoController(camera),
        cfg["max_actions"],
        cfg["stage"],
    )


def play_demo(
    log: RunLog,
    policy,
    skills,
    camera: Camera,
    vision: Vision,
    planner: Planner,
    controller: Controller,
    limit: int,
    stage: str,
):
    def observe(index):
        frame = log.emit("frame", frame_id=index, **camera.capture(log.folder, index))
        state = log.emit("state", frame_id=index, **vision.analyze(log.folder, frame))
        return frame, state

    state = {}
    outcome = "interrupted"
    try:
        frame, state = observe(0)
        for index in range(1, limit + 1):
            if state["phase"] != "battle":
                break
            proposal = planner.decide(frame, state, policy, skills)
            action = log.emit(
                "action", frame_id=frame["frame_id"], action_id=f"a{index:03}", **proposal
            )
            if action["type"] == "stop":
                log.emit(
                    "receipt",
                    action_id=action["action_id"],
                    after_frame=frame["frame_id"],
                    status="ok",
                    reason="stop",
                )
                break
            sent = controller.execute(action, state, vision)
            frame, state = observe(index)
            status, reason = controller.verify(action, state, sent)
            log.emit(
                "receipt",
                action_id=action["action_id"],
                after_frame=frame["frame_id"],
                status=status,
                reason=reason,
            )
            if status == "unknown":
                break
        if state["phase"] in ("win", "loss"):
            outcome = state["phase"]
    finally:
        result = log.emit(
            "result",
            group=policy["group"],
            stage=stage,
            p_id=policy["p_id"],
            e_id=policy["e_id"],
            outcome=outcome,
            life=state.get("life"),
            kills=state.get("kills"),
            manual=False,
            log=log.path.name,
            mode="demo",
        )
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="合成战场联调，默认离线")
    parser.add_argument(
        "--backend", choices=["mock", "deepseek"], default="mock", help="deepseek 会产生 API 费用"
    )
    parser.add_argument("--budget", action="store_true", help="只查询本机项目预算")
    parser.add_argument("--group", choices=["G0", "G1", "G2", "G3"], default="G2")
    parser.add_argument("--run-id", default="demo-" + uuid4().hex[:10])
    args = parser.parse_args()
    if args.budget:
        total, pending = Budget(ledger_path()).totals()
        print(f"本机项目累计估算（含预留） {total / 1e6:.6f} / 100 CNY，未结算 {pending} 笔")
        raise SystemExit(0)
    try:
        result = run_demo(args.group, args.run_id, backend=args.backend)
    except APIError as exc:
        parser.error(str(exc))
    except FileExistsError:
        parser.error("局号已存在，请指定新的 --run-id")
    print(json.dumps(result, ensure_ascii=False, indent=2))
    print("Demo only:", ROOT / "runs" / "demo" / args.run_id)
    if args.backend == "deepseek":
        total, pending = Budget(ledger_path()).totals()
        print(f"累计估算（含预留） {total / 1e6:.6f} / 100 CNY，未结算 {pending} 笔")
        if result["outcome"] == "interrupted":
            raise SystemExit("未完成模拟局，检查本局 decisions.jsonl")
