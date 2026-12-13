"""Start MongoDB and Kafka if they are installed in tools/, then the app.

Usage: python scripts/start.py [phone]"""
import atexit
import base64
import os
import shutil
import socket
import subprocess  # only runs programs installed by install_services.py # nosec B404
import sys
import threading
import time
import uuid
import webbrowser
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BACKEND = ROOT / "backend"
TOOLS = ROOT / "tools"
LOGS = BACKEND / "data" / "logs"
PORT = int(os.getenv("PORT", "8000"))
started: list = []


def port_open(port: int) -> bool:
    try:
        socket.create_connection(("127.0.0.1", port), timeout=0.5).close()
        return True
    except OSError:
        return False


def wait_for(port: int, process, seconds: int) -> bool:
    until = time.time() + seconds
    while time.time() < until:
        if port_open(port):
            return True
        if process and process.poll() is not None:
            break  # it stopped by itself
        time.sleep(0.5)
    return False


def find(*patterns):
    for pattern in patterns:
        for path in sorted(TOOLS.glob(pattern)):
            return path
    return None


def launch(name: str, command: list):
    LOGS.mkdir(parents=True, exist_ok=True)
    out = (LOGS / f"{name}.log").open("w")
    process = subprocess.Popen(command, stdout=out, stderr=subprocess.STDOUT)  # nosec B603
    started.append(process)
    return process


def stop_all():
    for process in started:
        if process.poll() is None:
            process.terminate()


def start_mongo() -> bool:
    server = find("mongodb*/bin/mongod.exe", "mongodb*/bin/mongod")
    if not server:
        return False
    process = None
    if not port_open(27017):
        data = TOOLS / "mongo-data"
        data.mkdir(parents=True, exist_ok=True)
        process = launch("mongodb", [str(server), "--dbpath", str(data), "--bind_ip", "127.0.0.1", "--port", "27017"])
    return wait_for(27017, process, 40)


def kafka_config(data: Path) -> str:
    return "\n".join([
        "process.roles=broker,controller",
        "node.id=1",
        "controller.quorum.bootstrap.servers=127.0.0.1:9093",
        "listeners=PLAINTEXT://127.0.0.1:9092,CONTROLLER://127.0.0.1:9093",
        "advertised.listeners=PLAINTEXT://127.0.0.1:9092",
        "inter.broker.listener.name=PLAINTEXT",
        "controller.listener.names=CONTROLLER",
        "listener.security.protocol.map=CONTROLLER:PLAINTEXT,PLAINTEXT:PLAINTEXT",
        f"log.dirs={data.as_posix()}",
        "num.partitions=1",
        "offsets.topic.replication.factor=1",
        "transaction.state.log.replication.factor=1",
        "transaction.state.log.min.isr=1",
        "share.coordinator.state.topic.replication.factor=1",
        "share.coordinator.state.topic.min.isr=1",
        "group.initial.rebalance.delay.ms=0",
        "log.cleaner.enable=false",  # compaction is unreliable on Windows
    ]) + "\n"


def start_kafka() -> bool:
    java = find("jdk*/bin/java.exe", "jdk*/bin/java")
    home = find("kafka_*")
    if not (java and home):
        return False
    if port_open(9092):
        return True
    data = TOOLS / "kafka-data"
    shutil.rmtree(data, ignore_errors=True)  # a clean log every start, like the demo data
    LOGS.mkdir(parents=True, exist_ok=True)
    config = LOGS / "kafka.properties"
    config.write_text(kafka_config(data), encoding="utf-8")
    base = [str(java), "-Xms256m", "-Xmx512m", f"-Dkafka.logs.dir={LOGS.as_posix()}",
            f"-Dlog4j2.configurationFile={(home / 'config' / 'log4j2.yaml').as_uri()}",
            "-cp", str(home / "libs" / "*")]
    cluster = "S" + base64.urlsafe_b64encode(uuid.uuid4().bytes).decode()[1:22]
    with (LOGS / "kafka-format.log").open("w") as out:
        done = subprocess.run(base + ["kafka.tools.StorageTool", "format", "-t", cluster,  # nosec B603
                                      "-c", str(config), "--standalone"], stdout=out, stderr=subprocess.STDOUT)
    if done.returncode:
        return False
    return wait_for(9092, launch("kafka", base + ["kafka.Kafka", str(config)]), 90)


def open_browser():
    if wait_for(PORT, None, 60):
        webbrowser.open(f"http://localhost:{PORT}")


def main():
    atexit.register(stop_all)
    for name, start, variable, value, log_name in (
            ("MongoDB", start_mongo, "MONGO_URL", "mongodb://127.0.0.1:27017", "mongodb"),
            ("Kafka", start_kafka, "KAFKA_BOOTSTRAP", "127.0.0.1:9092", "kafka")):
        if os.getenv(variable):
            continue  # pointed at a server somewhere else
        installed = find("mongodb*") if name == "MongoDB" else find("kafka_*")
        if not installed:
            print(f"{name}: not installed, using the built-in fallback (INSTALL_SERVICES.bat adds it)")
            continue
        print(f"{name}: starting...", flush=True)
        if start():
            os.environ[variable] = value
            print(f"{name}: running")
        else:
            print(f"{name}: did not start, using the built-in fallback. See backend/data/logs/{log_name}.log")

    if "--no-checks" not in sys.argv:  # code and security checks run in the background
        subprocess.Popen([sys.executable, str(ROOT / "scripts" / "check.py"), "--quiet"])  # nosec B603
    if "--no-browser" not in sys.argv:
        threading.Thread(target=open_browser, daemon=True).start()

    import uvicorn
    sys.path.insert(0, str(BACKEND))
    os.chdir(BACKEND)
    # phone mode listens on the network so a phone on the same Wi-Fi can connect
    host = "0.0.0.0" if "phone" in sys.argv else os.getenv("HOST", "127.0.0.1")  # nosec B104
    uvicorn.run("app.main:app", host=host, port=PORT, timeout_graceful_shutdown=2)


if __name__ == "__main__":
    main()
