from pathlib import Path

# 项目根目录，默认是脚本运行时所在目录
ROOT = Path.cwd()

# 输出文件
OUTPUT_FILE = ROOT / "project-tree.txt"

# 不需要展示的目录
EXCLUDED_DIRS = {
    ".git",
    ".idea",
    ".vscode",
    ".venv",
    "venv",
    "__pycache__",
    "node_modules",
    "dist",
    "build",
    "target",
    ".pytest_cache",
    ".mypy_cache",
    "logs",
}

# 不需要展示的文件
EXCLUDED_FILES = {
    ".DS_Store",
    "Thumbs.db",
    "project-tree.txt",
}

# 可选：限制最大递归深度
# None 表示不限制；例如设为 4，则最多显示 4 层
MAX_DEPTH = None


def should_ignore(path: Path) -> bool:
    if path.is_dir():
        return path.name in EXCLUDED_DIRS

    return path.name in EXCLUDED_FILES


def generate_tree(
    directory: Path,
    prefix: str = "",
    depth: int = 0,
) -> list[str]:
    if MAX_DEPTH is not None and depth >= MAX_DEPTH:
        return []

    try:
        entries = [
            entry
            for entry in directory.iterdir()
            if not should_ignore(entry)
        ]
    except PermissionError:
        return [f"{prefix}└── [无权限访问]"]

    # 文件夹在前，文件在后，并按名称排序
    entries.sort(key=lambda entry: (entry.is_file(), entry.name.lower()))

    lines: list[str] = []

    for index, entry in enumerate(entries):
        is_last = index == len(entries) - 1

        connector = "└── " if is_last else "├── "
        lines.append(f"{prefix}{connector}{entry.name}")

        if entry.is_dir():
            child_prefix = prefix + ("    " if is_last else "│   ")
            lines.extend(
                generate_tree(
                    entry,
                    prefix=child_prefix,
                    depth=depth + 1,
                )
            )

    return lines


def main() -> None:
    lines = [ROOT.name]
    lines.extend(generate_tree(ROOT))

    content = "\n".join(lines)

    OUTPUT_FILE.write_text(content, encoding="utf-8")

    print(content)
    print(f"\n工程树已保存到：{OUTPUT_FILE}")


if __name__ == "__main__":
    main()