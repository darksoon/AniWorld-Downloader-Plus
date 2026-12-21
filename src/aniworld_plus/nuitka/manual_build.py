import subprocess


def build():
    subprocess.run(
        [
            "python",
            "-m",
            "nuitka",
            "src/aniworld_plus",
        ],
        check=True,
    )


if __name__ == "__main__":
    build()
