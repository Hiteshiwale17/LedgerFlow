"""LedgerFlow Typer CLI covering migrations, workers, DLQ, reconciliation, ML, and demo seeding."""

from __future__ import annotations

import asyncio
import random
import subprocess
import sys
from datetime import timedelta
from pathlib import Path
from uuid import UUID

import typer
from rich.console import Console
from rich.table import Table
from sqlalchemy import text

from ledgerflow.adapters.settlement_csv import (
    CsvSettlementSource,
    InMemoryCsvSettlementSource,
    rows_to_csv_bytes,
)
from ledgerflow.application.ingest_event import IngestRequest
from ledgerflow.config import get_settings
from ledgerflow.container import build_container
from ledgerflow.domain.enums import EventType
from ledgerflow.domain.errors import AlreadyReconciledError, AlreadyRunningError, ConflictError
from ledgerflow.domain.models import MetricsSnapshot
from ledgerflow.domain.money import Money
from ledgerflow.generator.events import EventGenerator
from ledgerflow.generator.settlement import LedgerItem, generate_settlement_rows
from ledgerflow.observability.logging import configure_logging
from ledgerflow.workers.runner import WorkerRunner

app = typer.Typer(name="ledgerflow", help="LedgerFlow CLI operations.", no_args_is_help=True)
worker_app = typer.Typer(help="Worker process commands.")
dlq_app = typer.Typer(help="Dead-letter queue commands.")
reconcile_app = typer.Typer(help="Reconciliation commands.")
anomaly_app = typer.Typer(help="ML anomaly detection commands.")
drift_app = typer.Typer(help="PSI drift monitoring commands.")
db_app = typer.Typer(help="Database migration commands.")

app.add_typer(worker_app, name="worker")
app.add_typer(dlq_app, name="dlq")
app.add_typer(reconcile_app, name="reconcile")
app.add_typer(anomaly_app, name="anomaly")
app.add_typer(drift_app, name="drift")
app.add_typer(db_app, name="db")

console = Console()


@worker_app.command("run")
def worker_run() -> None:
    """Start the standalone async worker process."""
    cfg = get_settings()
    configure_logging(level=cfg.log_level, log_format=cfg.log_format)

    async def _run() -> None:
        container = build_container(cfg)
        runner = WorkerRunner(
            settings=cfg,
            uow_factory=container.uow,
            clock=container.clock,
        )
        try:
            await runner.run(install_signals=True)
        finally:
            await container.close()

    asyncio.run(_run())


@app.command("generate")
def generate(
    count: int = typer.Option(500, "--count", "-n", help="Number of synthetic events to ingest"),
    rate: int = typer.Option(0, "--rate", "-r", help="Optional max events/sec (0 = unlimited)"),
    duplicate_rate: float = typer.Option(0.05, "--dup-rate", help="Duplicate probability"),
    seed: int = typer.Option(42, "--seed", help="PRNG seed"),
) -> None:
    """Generate and ingest synthetic events directly through the IngestEvent use case."""
    cfg = get_settings()

    async def _run() -> None:
        container = build_container(cfg)
        gen = EventGenerator(seed=seed, duplicate_rate=duplicate_rate, key_prefix="cli")
        created = 0
        replayed = 0
        interval = (1.0 / rate) if rate > 0 else 0.0
        try:
            for _ in range(count):
                ev = gen.next_event()
                try:
                    outcome = await container.ingest.execute(
                        IngestRequest(
                            idempotency_key=ev.idempotency_key,
                            event_type=EventType(ev.event_type),
                            payer_account=ev.payer_account,
                            payee_account=ev.payee_account,
                            amount_minor=ev.amount_minor,
                            currency=ev.currency,
                            payload=ev.payload,
                        )
                    )
                    if type(outcome).__name__ == "CreatedOutcome":
                        created += 1
                    else:
                        replayed += 1
                except (ValueError, ConflictError):
                    pass
                if interval > 0:
                    await asyncio.sleep(interval)
        finally:
            await container.close()
        console.print(
            f"[green]Ingested {created} unique events ({replayed} idempotent replays).[/green]"
        )

    asyncio.run(_run())


@dlq_app.command("list")
def dlq_list(limit: int = typer.Option(50, "--limit", "-l")) -> None:
    """List dead-letter queue entries."""
    cfg = get_settings()

    async def _run() -> None:
        container = build_container(cfg)
        try:
            async with container.uow() as uow:
                rows = await uow.dlq.list_dlq(limit=limit)
        finally:
            await container.close()

        table = Table(title="Dead-Letter Queue")
        table.add_column("ID")
        table.add_column("Event ID")
        table.add_column("Attempts")
        table.add_column("Replay")
        table.add_column("Error")
        for r in rows:
            table.add_row(
                str(r.id),
                str(r.event_id),
                str(r.attempts),
                r.replay_result.value if r.replay_result else "-",
                r.error[:70],
            )
        console.print(table)

    asyncio.run(_run())


@dlq_app.command("replay")
def dlq_replay(
    event_id: str | None = typer.Option(None, "--event-id", help="Replay a specific event UUID"),
    replay_all: bool = typer.Option(False, "--all", help="Replay all DLQ items"),
    limit: int = typer.Option(200, "--limit"),
) -> None:
    """Replay DLQ events safely back into RECEIVED."""
    cfg = get_settings()

    async def _run() -> None:
        container = build_container(cfg)
        try:
            ids = [UUID(event_id)] if event_id else None
            replayed = await container.replay_dlq.execute(
                event_ids=ids,
                replay_all=replay_all or not event_id,
                limit=limit,
            )
        finally:
            await container.close()
        console.print(f"[green]Replayed {len(replayed)} DLQ events.[/green]")

    asyncio.run(_run())


@reconcile_app.command("run")
def reconcile_run(
    csv_path: Path = typer.Argument(..., exists=True, help="Path to settlement CSV"),
    tolerance_hours: int = typer.Option(24, "--tolerance-hours"),
) -> None:
    """Reconcile a settlement CSV against the PostgreSQL ledger."""
    cfg = get_settings()

    async def _run() -> int:
        container = build_container(cfg)
        try:
            source = CsvSettlementSource(csv_path)
            run, bad = await container.reconcile.execute(source, tolerance_hours=tolerance_hours)
            console.print(
                f"[green]Reconciliation {run.id} completed:[/green] "
                f"matched={run.total_matched}, mismatch={run.total_mismatch}, bad_rows={len(bad)}"
            )
            return 0
        except (AlreadyReconciledError, AlreadyRunningError) as exc:
            console.print(f"[yellow]{exc.message}[/yellow]")
            return 3
        finally:
            await container.close()

    code = asyncio.run(_run())
    raise typer.Exit(code=code)


@anomaly_app.command("score")
def anomaly_score(retrain: bool = typer.Option(False, "--retrain")) -> None:
    """Fit (if needed) IsolationForest and score unscored reconciliation mismatches."""
    cfg = get_settings()

    async def _run() -> None:
        container = build_container(cfg)
        try:
            res = await container.score_anomalies.execute(retrain=retrain)
        finally:
            await container.close()
        m = res.get("metrics", {})
        console.print(
            f"[green]Model {res['model_version']}:[/green] scored={res['scored_count']}, "
            f"anomalies={res['anomalies_found']} | "
            f"precision={m.get('precision')}, recall={m.get('recall')}, f1={m.get('f1')}"
        )

    asyncio.run(_run())


@drift_app.command("check")
def drift_check(window_minutes: int = typer.Option(720, "--window-minutes")) -> None:
    """Run PSI drift check on baseline vs current windows."""
    cfg = get_settings()

    async def _run() -> None:
        container = build_container(cfg)
        try:
            reports = await container.check_drift.execute(window_minutes=window_minutes)
        finally:
            await container.close()

        table = Table(title="PSI Drift Check")
        table.add_column("Feature")
        table.add_column("PSI")
        table.add_column("Status")
        for r in reports:
            psi_str = f"{r['psi']:.4f}" if r["psi"] is not None else "insufficient data"
            table.add_row(r["feature"], psi_str, r["status"])
        console.print(table)

    asyncio.run(_run())


@app.command("report")
def report() -> None:
    """Display summary metrics report for LedgerFlow."""
    cfg = get_settings()

    async def _run() -> None:
        container = build_container(cfg)
        try:
            ov = await container.stats.overview()
        finally:
            await container.close()

        table = Table(title="LedgerFlow Overview")
        table.add_column("Metric")
        table.add_column("Value")
        table.add_row("Ingested", str(ov["ingested"]))
        table.add_row("Posted", str(ov["posted"]))
        table.add_row("Queued", str(ov["queued"]))
        table.add_row("In-flight", str(ov["in_flight"]))
        table.add_row("DLQ", str(ov["dlq"]))
        table.add_row("Retries", str(ov["retries"]))
        table.add_row("p50 / p95 / p99 (ms)", f"{ov['p50_ms']} / {ov['p95_ms']} / {ov['p99_ms']}")
        table.add_row("Ledger Debit", Money(ov["ledger_debit_minor"]).format_inr())
        table.add_row("Ledger Credit", Money(ov["ledger_credit_minor"]).format_inr())
        table.add_row("Balanced", "YES" if ov["ledger_balanced"] else "NO")
        console.print(table)

    asyncio.run(_run())


@db_app.command("migrate")
def db_migrate(target: str = typer.Option("head", "--target")) -> None:
    """Run Alembic migrations."""
    res = subprocess.run([sys.executable, "-m", "alembic", "upgrade", target], check=False)
    raise typer.Exit(code=res.returncode)


@app.command("seed-demo")
def seed_demo(
    count: int = typer.Option(1200, "--count", "-n", help="Number of synthetic events to seed"),
    seed: int = typer.Option(42, "--seed"),
) -> None:
    """Populate DB with 24h realistic data (zero in-place UPDATEs on events/ledger)."""
    from datetime import UTC, datetime

    from ledgerflow.adapters.clock import FakeClock

    cfg = get_settings()

    async def _run() -> None:
        anchor_now = datetime.now(UTC)
        clock = FakeClock(initial=anchor_now - timedelta(hours=24))
        container = build_container(cfg, clock=clock)
        try:
            # Skip if already populated
            async with container.uow() as uow:
                ov = await uow.stats.get_overview(now=anchor_now)
            if ov["ingested"] >= 500:
                console.print(
                    f"[yellow]Database already contains {ov['ingested']} events. Skipping.[/yellow]"
                )
                return

            rng = random.Random(seed)
            half = count // 2
            second_half = count - half

            def _build_gaps(n: int, total_seconds: float) -> list[float]:
                if n <= 0:
                    return []
                weights = [rng.uniform(0.6, 1.4) for _ in range(n)]
                scale = total_seconds / sum(weights)
                return [w * scale for w in weights]

            half_seconds = 12.0 * 3600.0
            gaps_first = _build_gaps(half, half_seconds)
            gaps_second = _build_gaps(second_half, half_seconds)

            gen_baseline = EventGenerator(
                seed=seed,
                duplicate_rate=0.07,
                permanent_failure_rate=0.03,
                anomaly_rate=0.04,
                drift_shift=False,
                key_prefix="demo-base",
            )
            gen_current = EventGenerator(
                seed=seed + 1,
                duplicate_rate=0.07,
                permanent_failure_rate=0.03,
                anomaly_rate=0.04,
                drift_shift=True,
                key_prefix="demo-curr",
            )
            runner = WorkerRunner(
                settings=cfg,
                uow_factory=container.uow,
                clock=clock,
                worker_id="seed-worker-01",
            )

            console.print(
                f"Seeding {count} synthetic events across 24h (12h baseline + 12h shifted)..."
            )

            dup_count = 0
            ingested_count = 0
            posted_count = 0
            dlq_count = 0
            latencies_ms: list[float] = []
            snapshot_step_sec = 1800.0  # every 30 min across 24h (48 snapshots)
            next_snapshot_at = (
                anchor_now - timedelta(hours=24) + timedelta(seconds=snapshot_step_sec)
            )

            phases = [(gen_baseline, gaps_first), (gen_current, gaps_second)]
            for gen, gaps in phases:
                for gap in gaps:
                    event_ts = clock.now()
                    ev = gen.next_event()
                    try:
                        outcome = await container.ingest.execute(
                            IngestRequest(
                                idempotency_key=ev.idempotency_key,
                                event_type=EventType(ev.event_type),
                                payer_account=ev.payer_account,
                                payee_account=ev.payee_account,
                                amount_minor=ev.amount_minor,
                                currency=ev.currency,
                                payload=ev.payload,
                            )
                        )
                        if type(outcome).__name__ == "ReplayOutcome":
                            dup_count += 1
                        else:
                            ingested_count += 1
                            # Advance FakeClock by realistic received->processed latency (15-100ms)
                            proc_ms = rng.uniform(15.0, 100.0)
                            clock.set(event_ts + timedelta(milliseconds=proc_ms))
                            claimed = await runner.claim_uc.execute("seed-worker-01", batch_size=5)
                            for claimed_ev in claimed:
                                res = await runner.pool.process_one(claimed_ev)
                                if res == "posted":
                                    posted_count += 1
                                    latencies_ms.append(proc_ms)
                                elif res == "dlq":
                                    dlq_count += 1
                    except (ValueError, ConflictError):
                        pass

                    # Emit real cumulative metrics snapshots along the 24h timeline
                    next_event_ts = event_ts + timedelta(seconds=gap)
                    while next_snapshot_at <= next_event_ts and next_snapshot_at <= anchor_now:
                        s_lat = sorted(latencies_ms[-100:]) if latencies_ms else [0.0]
                        p50 = s_lat[len(s_lat) // 2]
                        p95 = s_lat[min(len(s_lat) - 1, int(len(s_lat) * 0.95))]
                        p99 = s_lat[min(len(s_lat) - 1, int(len(s_lat) * 0.99))]
                        async with container.uow() as uow:
                            await uow.stats.insert_snapshot(
                                MetricsSnapshot(
                                    ts=next_snapshot_at,
                                    ingested=ingested_count,
                                    posted=posted_count,
                                    retried=0,
                                    dlq=dlq_count,
                                    queue_depth=0,
                                    p50_ms=round(p50, 2),
                                    p95_ms=round(p95, 2),
                                    p99_ms=round(p99, 2),
                                    duplicates_served=dup_count,
                                )
                            )
                            await uow.commit()
                        next_snapshot_at += timedelta(seconds=snapshot_step_sec)

                    clock.set(next_event_ts)

            # Finalize clock at anchor_now and write fine-grained 15m window snapshots
            clock.set(anchor_now)
            s_lat = sorted(latencies_ms[-100:]) if latencies_ms else [0.0]
            p50 = s_lat[len(s_lat) // 2]
            p95 = s_lat[min(len(s_lat) - 1, int(len(s_lat) * 0.95))]
            p99 = s_lat[min(len(s_lat) - 1, int(len(s_lat) * 0.99))]
            async with container.uow() as uow:
                for i in range(15, -1, -1):
                    await uow.stats.insert_snapshot(
                        MetricsSnapshot(
                            ts=anchor_now - timedelta(minutes=i),
                            ingested=ingested_count,
                            posted=posted_count,
                            retried=0,
                            dlq=dlq_count,
                            queue_depth=0,
                            p50_ms=round(p50, 2),
                            p95_ms=round(p95, 2),
                            p99_ms=round(p99, 2),
                            duplicates_served=dup_count,
                        )
                    )
                await uow.commit()

            # Run a real reconciliation with controlled mismatches
            async with container.engine.connect() as conn:
                rows = (
                    await conn.execute(
                        text(
                            """
                            SELECT e.idempotency_key, le.amount_minor, le.created_at AS posted_at
                            FROM ledger_entries le
                            JOIN events e ON e.id = le.event_id
                            WHERE le.direction = 'DEBIT'
                            ORDER BY le.created_at DESC
                            LIMIT 1000
                            """
                        )
                    )
                ).all()

            items = [LedgerItem(r.idempotency_key, int(r.amount_minor), r.posted_at) for r in rows]
            if items:
                settlement = generate_settlement_rows(
                    items,
                    seed=seed,
                    missing_in_settlement_rate=0.05,
                    amount_diff_rate=0.06,
                    missing_in_ledger_count=12,
                    anomaly_amount_tamper_rate=0.04,
                )
                csv_bytes = rows_to_csv_bytes(settlement.rows)
                source = InMemoryCsvSettlementSource(csv_bytes, source_name="demo-settlement.csv")
                await container.reconcile.execute(source, as_of=anchor_now, tolerance_hours=0)

            # Fit & score anomalies (4% rate + baselines) and run 12h-vs-12h drift check
            score_res = await container.score_anomalies.execute(retrain=True)
            await container.check_drift.execute(window_minutes=720)

            console.print(
                f"[green]Demo seed complete![/green] ingested={ingested_count}, "
                f"posted={posted_count}, dlq={dlq_count}, dup_replays={dup_count}, "
                f"anomalies_scored={score_res['scored_count']}, "
                f"anomalies_found={score_res['anomalies_found']}, "
                f"model={score_res['model_version']}"
            )
        finally:
            await container.close()

    asyncio.run(_run())


@app.command("doctor")
def doctor() -> None:
    """Verify DB connectivity, schema, triggers, DLQ uniqueness, ledger balance, and assets."""
    cfg = get_settings()

    async def _run() -> int:
        checks: list[tuple[str, bool, str]] = []
        container = build_container(cfg)
        try:
            async with container.engine.connect() as conn:
                # 1. DB connectivity
                await conn.execute(text("SELECT 1"))
                checks.append(("Database connectivity", True, "SELECT 1 ok"))

                # 2. Alembic migration at 0009
                rev = (
                    await conn.execute(text("SELECT version_num FROM alembic_version LIMIT 1"))
                ).scalar_one_or_none()
                checks.append(("Alembic revision", rev == "0009", f"current={rev}"))

                # 3. Append-only triggers exist
                trg_cnt = int(
                    (
                        await conn.execute(
                            text(
                                "SELECT COUNT(*) FROM pg_trigger "
                                "WHERE tgname IN ("
                                "'trg_ledger_no_update_delete', 'trg_ledger_no_truncate'"
                                ")"
                            )
                        )
                    ).scalar_one()
                )
                checks.append(("Append-only ledger triggers", trg_cnt == 2, f"{trg_cnt}/2 present"))

                # 4. UNIQUE(event_id) on dead_letter_events
                uq_cnt = int(
                    (
                        await conn.execute(
                            text(
                                "SELECT COUNT(*) FROM pg_constraint "
                                "WHERE conname = 'uq_dlq_event_id'"
                            )
                        )
                    ).scalar_one()
                )
                checks.append(("DLQ UNIQUE(event_id)", uq_cnt == 1, f"present={uq_cnt == 1}"))

                # 5. Double-entry ledger balance
                sums = (
                    await conn.execute(
                        text(
                            """
                            SELECT
                                COALESCE(
                                    SUM(amount_minor) FILTER (WHERE direction='DEBIT'), 0
                                ) AS dr,
                                COALESCE(
                                    SUM(amount_minor) FILTER (WHERE direction='CREDIT'), 0
                                ) AS cr
                            FROM ledger_entries
                            """
                        )
                    )
                ).one()
                balanced = int(sums.dr) == int(sums.cr)
                checks.append(
                    (
                        "Ledger balanced (DR = CR)",
                        balanced,
                        f"{Money(int(sums.dr)).format_inr()} vs {Money(int(sums.cr)).format_inr()}",
                    )
                )

                # 6. Duplicate DLQ rows check
                dup_dlq = int(
                    (
                        await conn.execute(
                            text(
                                "SELECT COUNT(*) FROM ("
                                "  SELECT event_id FROM dead_letter_events "
                                "  GROUP BY event_id HAVING COUNT(*) > 1"
                                ") d"
                            )
                        )
                    ).scalar_one()
                )
                checks.append(("No duplicate DLQ rows", dup_dlq == 0, f"duplicates={dup_dlq}"))

                # 7. Built frontend bundle
                web_ok = (Path.cwd() / "web" / "dist" / "index.html").is_file()
                checks.append(("Built frontend (web/dist)", web_ok, f"exists={web_ok}"))

                # 8. ML model registry
                from ledgerflow.ml.registry import ModelRegistry

                meta = ModelRegistry(cfg.models_dir).load_latest_metadata()
                checks.append(
                    (
                        "ML model artifact",
                        meta is not None,
                        meta["model_version"] if meta else "not trained yet (run anomaly score)",
                    )
                )
        except Exception as exc:
            checks.append(("Doctor execution", False, str(exc)))
        finally:
            await container.close()

        table = Table(title="LedgerFlow Doctor")
        table.add_column("Check")
        table.add_column("Status")
        table.add_column("Detail")
        all_ok = True
        for name, ok, detail in checks:
            if not ok:
                all_ok = False
            table.add_row(name, "[green]PASS[/green]" if ok else "[red]FAIL[/red]", detail)
        console.print(table)
        return 0 if all_ok else 1

    raise typer.Exit(code=asyncio.run(_run()))


if __name__ == "__main__":
    app()
