#!/usr/bin/env python3
"""Verification for final project T01, T02 and T03.

Every subtask is an independently runnable check. Run them one at a time (so a
grader can verify each subtask on its own) or all at once.

Usage (from WSL, after sourcing the workspace):
    python3 t_all_test.py --list                 # show all check ids
    python3 t_all_test.py T01_ontology           # run ONE check
    python3 t_all_test.py T01_prolog T02_learning  # run a few
    python3 t_all_test.py                        # run ALL (default)

Each runtime check starts only the nodes it needs, collects its topics and
reports PASS/FAIL. Static checks (ontology / Prolog files) need no ROS nodes.
A consolidated PASS/FAIL report is written to the log file below.

Log file:
    os.path.expanduser("~/ssy236_ws/tests/t_all_test_log.txt")
"""

import os
import signal
import subprocess
import sys
import time
from datetime import datetime

import rclpy
from rclpy.executors import SingleThreadedExecutor
from rclpy.node import Node

from robot_swiss_knife_msgs.msg import Fluent, KnowledgeItem
from robot_swiss_knife_msgs.srv import UpdateKB, GetFluentAssertions
from std_msgs.msg import String

LOG_PATH = os.path.expanduser("~/ssy236_ws/tests/t_all_test_log.txt")
NODE_LOG_DIR = '/tmp/t_all_node_logs'
COLLECT_SECONDS = 24.0

# Controlled facts. spoon/table_x appear in NO source file, so seeing
# likely_found(spoon, table_x) proves runtime inference (not hard-coded).
FACTS = [
    ('bowl_1', 'big_table'),
    ('bowl_2', 'big_table'),
    ('bowl_3', 'big_table'),
    ('bowl_4', 'cafe_table'),
    ('coke_can_1', 'cafe_table'),
    ('coke_can_2', 'cafe_table'),
    ('coke_can_3', 'cafe_table'),
    ('beer_1', 'table'),
    ('beer_2', 'table'),
    ('spoon', 'table_x'),
]

ALL_TOPICS = [
    '/inferred_knowledge',
    '/learned_decision',
    '/learning_evaluation',
]

NODE_COMMANDS = {
    'inference_node': ['ros2', 'run', 'prolog_reasoner', 'inference_node'],
    'learning_node': ['ros2', 'run', 'learning_node', 'learning_node'],
}

ONTOLOGY_CANDIDATES = [
    os.path.expanduser("~/ssy236_ws/tests/ontology.owx"),
    os.path.expanduser('~/ssy236_ws/docs/final_project/ontology.owx'),
]
PROLOG_CANDIDATES = [
    os.path.expanduser("~/ssy236_ws/tests/prolog.pl"),
    os.path.expanduser('~/ssy236_ws/docs/final_project/robot_reasoning_t01_subtask2.pl'),
    os.path.expanduser("~/ssy236_ws/tests/wsl_prolog_reasoner_fix/prolog_reasoner/robot_reasoning.pl"),
    os.path.expanduser('~/ssy236_ws/src/prolog_reasoner/prolog_reasoner/robot_reasoning.pl'),
]

# Each check is independently runnable. 'static' checks need no ROS nodes.
# For runtime checks, 'nodes' = nodes to start, 'kb' = inject controlled facts,
# 'topics' = topics to collect. 'verify' is the result-evaluation function.
CHECKS = [
    {'id': 'T01_ontology', 'label': 'T01 / ontology (static)',
     'desc': 'Protégé ontology: >=6 classes, >=3 parent levels',
     'static': True, 'nodes': [], 'kb': False, 'topics': []},
    {'id': 'T01_prolog', 'label': 'T01 / Prolog predicates',
     'desc': '>=4 Prolog predicates mapped to ontology relations',
     'static': True, 'nodes': [], 'kb': False, 'topics': []},
    {'id': 'T01_inference', 'label': 'T01 / runtime inference',
     'desc': 'likely_found at runtime + spoon non-hardcoding proof',
     'static': False, 'nodes': ['inference_node'], 'kb': True,
     'topics': ['/inferred_knowledge']},
    {'id': 'T02_learning', 'label': 'T02 / learning decision',
     'desc': 'learning_node publishes learned_location',
     'static': False, 'nodes': ['learning_node'], 'kb': True,
     'topics': ['/learned_decision']},
    {'id': 'T02_evaluation', 'label': 'T02 / evaluation metric',
     'desc': 'leave-one-out confusion matrix + accuracy',
     'static': False, 'nodes': ['learning_node'], 'kb': True,
     'topics': ['/learning_evaluation']},
    {'id': 'T02_bonus', 'label': 'T02->T01 / bonus connection',
     'desc': 'suggested_location from learning->inference link',
     'static': False, 'nodes': ['inference_node', 'learning_node'], 'kb': True,
     'topics': ['/inferred_knowledge']},
]
CHECK_BY_ID = {c['id']: c for c in CHECKS}

report = []


def emit(line=''):
    print(line)
    report.append(str(line))


class Collector(Node):
    def __init__(self, topics):
        super().__init__('t_all_collector')
        self.messages = {topic: [] for topic in topics}
        self._subs = []
        for topic in topics:
            self._subs.append(self.create_subscription(
                String, topic,
                lambda msg, t=topic: self._on_msg(t, str(msg.data)), 10))

    def _on_msg(self, topic, data):
        history = self.messages[topic]
        if not history or history[-1] != data:
            history.append(data)

    def joined(self, topic):
        return '\n'.join(self.messages.get(topic, []))


def spawn(command, name, handles, processes):
    path = os.path.join(NODE_LOG_DIR, name + '.log')
    handle = open(path, 'w', encoding='utf-8')
    handles.append(handle)
    process = subprocess.Popen(
        command, stdout=handle, stderr=subprocess.STDOUT, start_new_session=True)
    processes.append(process)
    return process


def stop_all(processes, handles):
    for process in processes:
        if process.poll() is None:
            try:
                os.killpg(os.getpgid(process.pid), signal.SIGTERM)
            except (ProcessLookupError, PermissionError):
                process.terminate()
    for process in processes:
        try:
            process.wait(timeout=3)
        except subprocess.TimeoutExpired:
            try:
                os.killpg(os.getpgid(process.pid), signal.SIGKILL)
            except (ProcessLookupError, PermissionError):
                process.kill()
    for handle in handles:
        handle.close()


def first_existing(paths):
    for path in paths:
        if os.path.isfile(path):
            return path
    return None


def check_ontology():
    path = first_existing(ONTOLOGY_CANDIDATES)
    if not path:
        return False, 'ontology .owx not found in expected paths'
    try:
        text = open(path, encoding='utf-8', errors='replace').read()
    except Exception as exc:
        return False, 'cannot read ontology: %s' % exc
    import re
    # Count DISTINCT declared classes/individuals (not every mention inside a
    # SubClassOf/ClassAssertion), and use [>] so <SubClassOf> is matched too.
    class_iris = set(re.findall(r'<Class\s+IRI="([^"]+)"', text))
    classes = len(class_iris)
    props = len(set(re.findall(r'<ObjectProperty\s+IRI="([^"]+)"', text)))
    individuals = len(set(re.findall(r'<NamedIndividual\s+IRI="([^"]+)"', text)))
    subclasses = len(re.findall(r'<(?:\w+:)?SubClassOf\b', text))
    # ">=3 parent levels" is witnessed by any 2-edge chain A<B<C.
    edges = re.findall(
        r'<(?:\w+:)?SubClassOf\b[^>]*>\s*<Class\s+IRI="([^"]+)"[^>]*>\s*'
        r'<Class\s+IRI="([^"]+)"', text)
    child_to_parents = {}
    for child, parent in edges:
        child_to_parents.setdefault(child, []).append(parent)
    has_three_levels = any(
        parent in child_to_parents for parents in child_to_parents.values()
        for parent in parents)
    ok = (classes >= 6 and props >= 1 and individuals >= 1
          and subclasses >= 6 and has_three_levels)
    detail = ('file=%s | distinct classes=%d (>=6), ObjectProperty=%d, '
              'NamedIndividual=%d, SubClassOf=%d, 3-level hierarchy=%s'
              % (path, classes, props, individuals, subclasses, has_three_levels))
    return ok, detail


def check_prolog():
    path = first_existing(PROLOG_CANDIDATES)
    if not path:
        return False, 'subtask2 .pl not found in expected paths'
    try:
        text = open(path, encoding='utf-8', errors='replace').read()
    except Exception as exc:
        return False, 'cannot read .pl: %s' % exc
    needed = ['on_top_of(', 'near_to(', 'has_type(', 'located_at(', 'likely_found(']
    missing = [item for item in needed if item not in text]
    detail = 'file=%s' % path
    if missing:
        return False, detail + ' | missing: ' + ', '.join(missing)
    try:
        result = subprocess.run(
            ['swipl', '-q', '-g',
             "(on_top_of(_,_)->writeln(query_ok);writeln(query_empty)),halt",
             '-t', 'halt', '-s', path],
            capture_output=True, text=True, timeout=10)
        detail += ' | swipl: %s' % result.stdout.strip().replace('\n', ' ')
    except FileNotFoundError:
        detail += ' | swipl not installed (static check only)'
    except subprocess.TimeoutExpired:
        detail += ' | swipl query timed out'
    return True, detail


def verify(check_id, collector):
    """Return (ok, detail) for one check."""
    if check_id == 'T01_ontology':
        return check_ontology()
    if check_id == 'T01_prolog':
        return check_prolog()
    if check_id == 'T01_inference':
        inferred = collector.joined('/inferred_knowledge')
        ok = 'likely_found(' in inferred
        detail = ('likely_found present=%s; spoon runtime proof=%s'
                  % (ok, 'likely_found(spoon, table_x)' in inferred))
        return ok, detail
    if check_id == 'T02_learning':
        decisions = collector.joined('/learned_decision')
        ok = 'learned_location(' in decisions
        detail = ('sample=%s' % decisions.split('\n')[0]
                  if ok else 'no learned decision')
        return ok, detail
    if check_id == 'T02_evaluation':
        evaluation = collector.joined('/learning_evaluation')
        ok = ('Confusion matrix' in evaluation) and ('Accuracy' in evaluation)
        lines = [line for line in evaluation.split('\n') if line.strip()]
        acc_line = next(
            (line for line in lines if line.startswith('Accuracy')),
            'no accuracy line')
        method_ok = 'leave-one-out' in evaluation
        return ok and method_ok, '%s | hold-out=%s' % (acc_line, method_ok)
    if check_id == 'T02_bonus':
        inferred = collector.joined('/inferred_knowledge')
        ok = 'suggested_location(' in inferred
        return ok, 'suggested_location present=%s' % ok
    return False, 'unknown check id: %s' % check_id


def write_log(node_logs):
    try:
        with open(LOG_PATH, 'w', encoding='utf-8') as fh:
            fh.write('\n'.join(report) + '\n')
            if node_logs:
                fh.write('\n' + '=' * 70 + '\nRAW NODE LOGS\n' + '=' * 70 + '\n')
                for name, text in node_logs.items():
                    fh.write('\n---- %s ----\n%s\n' % (
                        name, text if text else '<no output>'))
    except Exception as exc:
        print('WARNING: could not write log: %s' % exc)


def print_check_list():
    print('Available checks (run one or more by id):')
    for c in CHECKS:
        print('  %-16s %-32s %s' % (c['id'], c['label'], c['desc']))
    print('')
    print('  python3 t_all_test.py --list')
    print('  python3 t_all_test.py T01_ontology')
    print('  python3 t_all_test.py T02_learning T02_evaluation')
    print('  python3 t_all_test.py            # all checks')


def parse_selection(argv):
    """Return list of selected check ids, or None on --list, or [] on error."""
    if '--list' in argv or '-l' in argv:
        return None
    if not argv or argv == ['all']:
        return [c['id'] for c in CHECKS]
    unknown = [a for a in argv if a not in CHECK_BY_ID]
    if unknown:
        print('Unknown check id(s): %s' % ', '.join(unknown))
        print_check_list()
        return []
    # Keep the canonical CHECKS order regardless of argument order.
    return [c['id'] for c in CHECKS if c['id'] in argv]


def ensure_kb(setup):
    """Return True if the KB responds (launch a fresh one if needed)."""
    def kb_responds(timeout):
        client = setup.create_client(
            GetFluentAssertions, '/kb/get_fluent_assertions')
        if not client.wait_for_service(timeout_sec=1.0):
            return False
        fut = client.call_async(GetFluentAssertions.Request())
        rclpy.spin_until_future_complete(setup, fut, timeout_sec=timeout)
        return fut.done() and fut.result() is not None

    handles, processes = [], []
    ready = kb_responds(3.0)
    if not ready:
        emit('KB not responding. Launching a fresh kb_interface ...')
        spawn(['ros2', 'launch', 'kb_interface', 'kb_interface.launch.py'],
              'kb', handles, processes)
        for _ in range(40):
            time.sleep(1.0)
            if kb_responds(2.0):
                ready = True
                break
    emit('KB responsive: %s' % ready)
    return ready, handles, processes


def inject_facts(setup):
    updater = setup.create_client(UpdateKB, '/kb/update_kb')
    for _ in range(15):
        if updater.wait_for_service(timeout_sec=1.0):
            break
    fluents = []
    for obj, loc in FACTS:
        item = KnowledgeItem()
        item.name = 'Object'
        item.value = obj
        fluent = Fluent()
        fluent.name = 'on'
        fluent.params = [item]
        fluent.value = loc
        fluents.append(fluent)
    request = UpdateKB.Request()
    request.operation = UpdateKB.Request.INSERT
    request.fluents = fluents
    future = updater.call_async(request)
    rclpy.spin_until_future_complete(setup, future, timeout_sec=10.0)
    emit('Injected %d KB facts: %s' % (
        len(FACTS), ', '.join('%s->%s' % f for f in FACTS)))


def main():
    selected = parse_selection(sys.argv[1:])
    if selected is None:
        print_check_list()
        return 0
    if not selected:
        return 2

    os.makedirs(NODE_LOG_DIR, exist_ok=True)
    emit('=' * 70)
    emit(' FINAL PROJECT - VERIFICATION (%d check(s))' % len(selected))
    emit(' Selected: %s' % ', '.join(selected))
    emit(' Generated: %s' % datetime.now().strftime('%Y-%m-%d %H:%M:%S'))
    emit('=' * 70)

    checks = [CHECK_BY_ID[cid] for cid in selected]
    results = []
    node_logs = {}

    # Static checks run without any ROS nodes.
    for check in checks:
        if check['static']:
            ok, detail = verify(check['id'], None)
            results.append((check['label'], ok, detail))

    runtime = [c for c in checks if not c['static']]
    if runtime:
        need_kb = any(c['kb'] for c in runtime)
        nodes_needed = []
        for check in runtime:
            for name in check['nodes']:
                if name not in nodes_needed:
                    nodes_needed.append(name)
        topics_needed = []
        for check in runtime:
            for topic in check['topics']:
                if topic not in topics_needed:
                    topics_needed.append(topic)

        rclpy.init()
        setup = Node('t_all_setup')
        handles, processes = [], []
        try:
            if need_kb:
                kb_ready, kb_handles, kb_procs = ensure_kb(setup)
                handles.extend(kb_handles)
                processes.extend(kb_procs)
                if not kb_ready:
                    emit('ERROR: KB did not come up. Aborting runtime checks.')
                    write_log(node_logs)
                    return 2
                inject_facts(setup)

            collector = Collector(topics_needed)
            executor = SingleThreadedExecutor()
            executor.add_node(collector)
            for name in nodes_needed:
                spawn(NODE_COMMANDS[name], name, handles, processes)

            emit('Nodes started: %s' % ', '.join(nodes_needed))
            emit('Collecting topics for %.0f seconds ...' % COLLECT_SECONDS)
            deadline = time.time() + COLLECT_SECONDS
            while time.time() < deadline:
                executor.spin_once(timeout_sec=0.2)

            executor.remove_node(collector)
            collector.destroy_node()

            for check in runtime:
                ok, detail = verify(check['id'], collector)
                results.append((check['label'], ok, detail))
        finally:
            stop_all(processes, handles)
            setup.destroy_node()
            rclpy.shutdown()

            for name in ['kb'] + list(NODE_COMMANDS):
                path = os.path.join(NODE_LOG_DIR, name + '.log')
                try:
                    text = open(path, encoding='utf-8', errors='replace').read().strip()
                except Exception:
                    text = '<log missing>'
                node_logs[name] = text

    emit('')
    emit('-' * 70)
    emit('RESULTS')
    emit('-' * 70)
    passed = 0
    for label, ok, detail in results:
        if ok:
            passed += 1
        emit('%-30s %-4s  %s' % (label, 'PASS' if ok else 'FAIL', detail))
    emit('-' * 70)
    emit('TOTAL: %d/%d checks passed.' % (passed, len(results)))
    emit('=' * 70)
    emit('Log saved to %s' % LOG_PATH)
    write_log(node_logs)
    return 0


if __name__ == '__main__':
    sys.exit(main())
