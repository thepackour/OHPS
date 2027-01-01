import ast
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from deploy.changed_services import ALL, API, BOT, CHECKER, STATUS, WEB, services_for, services_to_restart

ROOT = Path(__file__).resolve().parent.parent
ENTRY_POINTS = {
    BOT: ('main.OHPS_helper_ctx', 'main.admin'),
    API: ('main.api.app',),
    WEB: ('main.web.app',),
    STATUS: ('main.status.app',),
    CHECKER: ('main.checker.app',),
}


def module_file(name):
    path = ROOT.joinpath(*name.split('.'))
    for file in (path.with_suffix('.py'), path / '__init__.py'):
        if file.is_file(): return file


def imported_files(entry_points):
    """entry_points에서 시작해 import로 이어지는 main/ 안의 파일"""
    found, queue = set(), list(entry_points)
    while queue:
        name = queue.pop()
        file = module_file(name)
        if file is None or file in found: continue
        found.add(file)
        if '.' in name: queue.append(name.rpartition('.')[0])
        package = name if file.name == '__init__.py' else name.rpartition('.')[0]
        for node in ast.walk(ast.parse(file.read_text(encoding='utf-8'))):
            if isinstance(node, ast.Import):
                queue += [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom):
                base = node.module or ''
                if node.level:
                    parent = package.split('.')[:len(package.split('.')) - node.level + 1]
                    base = '.'.join(parent + ([base] if base else []))
                queue += [base] + [f'{base}.{alias.name}' for alias in node.names]
    return {file.relative_to(ROOT).as_posix() for file in found}


class OwnersTest(unittest.TestCase):
    def test_paths(self):
        for path, expected in {
            'main/OHPS_helper_ctx.py': {BOT},
            'main/admin.py': {BOT},
            'main/web/templates/home.html': {WEB},
            'main/db/json/charts.json': {WEB},
            'main/api/data.py': {API, CHECKER},
            'main/api/discord.py': {API, STATUS, CHECKER},
            'main/status/images/normal.png': {STATUS},
            'main/checker/compare.py': {CHECKER},
            'main/db/database.py': set(ALL),
            'main/config.py': set(ALL),
            'main/new_package/new.py': set(ALL),
            'requirements.txt': set(ALL),
            'docker-compose.yml': set(ALL),
            'docs/deploy.md': set(),
            'test/test_web.py': set(),
            '.github/workflows/deploy.yml': set(),
        }.items():
            with self.subTest(path):
                self.assertEqual(services_for(path), expected)

    def test_every_import_restarts_its_service(self):
        """실패하면 서비스가 새로 쓰기 시작한 파일을 changed_services.py의 OWNERS에 반영한다."""
        for service, entry_points in ENTRY_POINTS.items():
            files = imported_files(entry_points)
            self.assertGreater(len(files), 1)
            for path in files:
                with self.subTest(service=service, path=path):
                    self.assertIn(service, services_for(path))

    def test_charts_are_only_read_by_web(self):
        users = [path.relative_to(ROOT).as_posix() for path in (ROOT / 'main').rglob('*.py')
                 if 'charts.json' in path.read_text(encoding='utf-8')]
        self.assertEqual(users, ['main/web/data.py'])


class RestartTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(tmp.name)
        self.git('init', '-q')
        self.first = self.commit('main/config.py')

    def git(self, *args):
        return subprocess.run(['git', '-c', 'user.name=test', '-c', 'user.email=test@example.com',
                               '-c', 'commit.gpgsign=false', *args],
                              check=True, capture_output=True, text=True).stdout.strip()

    def commit(self, path):
        file = Path(path)
        file.parent.mkdir(parents=True, exist_ok=True)
        with file.open('a') as f: f.write('x\n')
        self.git('add', '.')
        self.git('commit', '-qm', path)
        return self.git('rev-parse', 'HEAD')

    def test_nothing_changed(self):
        self.commit('docs/deploy.md')
        self.assertEqual(services_to_restart(dict.fromkeys(ALL, self.first)), [])

    def test_only_bot_changed(self):
        self.commit('main/admin.py')
        self.assertEqual(services_to_restart(dict.fromkeys(ALL, self.first)), [BOT])

    def test_each_service_is_compared_with_its_own_version(self):
        """앞선 배포에서 건너뛰거나 실패한 서비스의 변경을 놓치지 않는다."""
        second = self.commit('main/web/app.py')
        self.commit('main/admin.py')
        running = {BOT: self.first, API: self.first, WEB: self.first, STATUS: second, CHECKER: second}
        self.assertEqual(services_to_restart(running), [BOT, WEB])

    def test_unknown_version_restarts(self):
        running = {BOT: self.first, API: '0' * 40, WEB: self.first}
        self.assertEqual(services_to_restart(running), [API, STATUS, CHECKER])


if __name__ == '__main__':
    unittest.main()
