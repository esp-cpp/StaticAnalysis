import json
import os
import shutil
import subprocess
import tempfile
import unittest

PROJECT_PATH = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# Each of these has to arrive as it is
FILE_NAMES = [
    "plain.cpp",
    "a b.hpp",
    "$HOME.cpp",
    "it's.cpp",
    "*.cpp",
    "a;b&c.h",
    "(1).c",
]


def bash_is_new_enough():
    if shutil.which("bash") is None or shutil.which("nproc") is None:
        return False
    test = "((BASH_VERSINFO[0] * 100 + BASH_VERSINFO[1] >= 404))"
    return subprocess.run(["bash", "-c", test], check=False).returncode == 0


@unittest.skipUnless(bash_is_new_enough(), "needs nproc and bash 4.4 or newer")
class TestEntrypoint(unittest.TestCase):
    """Run the scripts of the action, with stand-ins for the tools that check the code"""

    def setUp(self):
        self.root = os.path.realpath(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.root)
        self.workspace = f"{self.root}/workspace"
        self.source = f"{self.root}/src"
        self.fork = f"{self.root}/remote/somebody/project"
        self.tools = f"{self.root}/bin"
        for path in (self.workspace, self.fork, self.tools, f"{self.root}/home"):
            os.makedirs(path)

        # The scripts are in /src in the image
        shutil.copytree(f"{PROJECT_PATH}/src", self.source)
        for name in ("entrypoint.sh", "entrypoint_cpp.sh", "entrypoint_python.sh"):
            with open(f"{PROJECT_PATH}/{name}", encoding="utf-8") as file:
                script = file.read()
            script = script.replace("/src/", f"{self.source}/")
            script = script.replace("cd /\n", f"cd {self.root}\n")
            with open(f"{self.source}/{name}", "w", encoding="utf-8") as file:
                file.write(script)

        for name in ("cppcheck", "run-clang-tidy-20", "pylint"):
            with open(f"{self.tools}/{name}", "w", encoding="utf-8") as file:
                file.write(
                    "#!/usr/bin/env python3\n"
                    "import json, sys\n"
                    f"json.dump(sys.argv[1:], open('{self.root}/{name}.json', 'w'))\n"
                    "for arg in sys.argv:\n"
                    "    if arg.startswith('--output-file='):\n"
                    "        open(arg.split('=', 1)[1], 'w').write('')\n"
                )
            os.chmod(f"{self.tools}/{name}", 0o755)

    def git(self, *args):
        name = ["-c", "user.name=test", "-c", "user.email=test@example.com"]
        subprocess.run(["git", *name, *args], cwd=self.fork, check=True)

    def write(self, path, content="int i;\n"):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as file:
            file.write(content)

    def commit_fork(self):
        self.git("init", "-q", "-b", "change")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "test")

    def run_action(self, event="pull_request_target", **inputs):
        env = {
            "PATH": f"{self.tools}:{os.environ['PATH']}",
            "HOME": f"{self.root}/home",
            "GITHUB_WORKSPACE": self.workspace,
            "GITHUB_EVENT_NAME": event,
            "GITHUB_SHA": "1234",
            "INPUT_REPO": "me/project",
            "INPUT_PR_REPO": "somebody/project",
            "INPUT_PR_HEAD": "change",
            "INPUT_PR_NUM": "1",
            "INPUT_LANGUAGE": "C++",
            "INPUT_USE_CMAKE": "false",
            "INPUT_FORCE_CONSOLE_PRINT": "true",
            # The forks are here, and not on GitHub
            "GIT_CONFIG_COUNT": "1",
            "GIT_CONFIG_KEY_0": f"url.{self.root}/remote/.insteadOf",
            "GIT_CONFIG_VALUE_0": "https://www.github.com/",
        }
        for name in ("pythonLocation", "LD_LIBRARY_PATH", "VIRTUAL_ENV"):
            if name in os.environ:
                env[name] = os.environ[name]
        env.update({f"INPUT_{name.upper()}": value for name, value in inputs.items()})
        return subprocess.run(
            ["bash", f"{self.source}/entrypoint.sh"],
            cwd=self.workspace,
            env=env,
            check=False,
            capture_output=True,
            text=True,
        )

    def arguments(self, tool):
        try:
            with open(f"{self.root}/{tool}.json", encoding="utf-8") as file:
                return json.load(file)
        except FileNotFoundError:
            return None

    def test_names_arrive_as_they_are(self):
        """What a file is called does not matter: it is one argument"""

        for name in FILE_NAMES:
            self.write(f"{self.fork}/main/{name}")
        self.commit_fork()
        result = self.run_action(cppcheck_args="--enable=all")

        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        arguments = self.arguments("cppcheck")
        files = sorted(arg for arg in arguments if arg.startswith("/"))
        main = f"{self.workspace}/pr_tree/main"
        self.assertEqual(files, sorted(f"{main}/{name}" for name in FILE_NAMES))
        others = [arg for arg in arguments if not arg.startswith("/")]
        self.assertEqual(others[0], "-j")
        self.assertEqual(others[2:], ["--enable=all", "--output-file=cppcheck.txt"])

    def test_arguments_of_the_workflow_are_evaluated(self):
        """Quotes and variables in the inputs work as in a shell"""

        self.write(f"{self.fork}/main/plain.cpp")
        self.commit_fork()
        result = self.run_action(
            cppcheck_args="--list=$GITHUB_WORKSPACE/s.txt\n --name='a b' --enable=all"
        )

        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        for arg in (f"--list={self.workspace}/pr_tree/s.txt", "--name=a b"):
            self.assertIn(arg, self.arguments("cppcheck"))

    def test_results_are_written_into_a_new_directory(self):
        """A directory 'build' in the code is not used for the results"""

        self.write(f"{self.root}/elsewhere", "as it was")
        self.write(f"{self.fork}/main/plain.cpp")
        os.makedirs(f"{self.fork}/build")
        for name in ("cppcheck.txt", "clang_tidy.txt"):
            os.symlink(f"{self.root}/elsewhere", f"{self.fork}/build/{name}")
        self.commit_fork()
        result = self.run_action()

        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        with open(f"{self.root}/elsewhere", encoding="utf-8") as file:
            self.assertEqual(file.read(), "as it was")

    def test_code_of_a_fork_is_only_read(self):
        """No CMake, no clang-tidy and no pylint for a fork with [pull_request_target]"""

        self.write(f"{self.fork}/main/plain.cpp")
        self.write(f"{self.fork}/main/plain.py")
        self.commit_fork()

        self.assertEqual(self.run_action().returncode, 0)
        self.assertIsNotNone(self.arguments("cppcheck"))
        self.assertIsNone(self.arguments("run-clang-tidy-20"))
        os.remove(f"{self.root}/cppcheck.json")
        shutil.rmtree(f"{self.workspace}/pr_tree")

        for inputs in ({"use_cmake": "true"}, {"language": "Python"}):
            result = self.run_action(python_dirs="main", **inputs)
            self.assertEqual(result.returncode, 1)
            self.assertIn("::error::", result.stdout)
            self.assertIsNone(self.arguments("cppcheck"))
            self.assertIsNone(self.arguments("pylint"))

    def test_own_branches_and_other_events(self):
        """Without a fork, all tools are run as before"""

        self.write(f"{self.fork}/main/plain.cpp")
        self.commit_fork()
        result = self.run_action(repo="somebody/project")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIsNotNone(self.arguments("run-clang-tidy-20"))

        self.write(f"{self.workspace}/main/a b.py", "i = 1\n")
        result = self.run_action(
            event="push", language="Python", python_dirs="main", pylint_args="--x='1 2'"
        )
        arguments = self.arguments("pylint")
        self.assertIn(f"{self.workspace}/main/a b.py", arguments, result.stderr)
        self.assertIn("--x=1 2", arguments)


if __name__ == "__main__":
    unittest.main()
