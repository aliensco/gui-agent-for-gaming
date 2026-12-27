"""After printing the locally completed report, rebuild only its matching mail archive."""
import hashlib
import json
import re
import sys
import zipfile
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from shutil import copyfile

TEMPLATE = "计算机视觉26秋期末作业-组长学号-组长姓名-专业"
MANIFEST = "verification/submission.json"
HERE = Path(__file__).resolve().parent


def check(ok, message):
    if not ok:
        raise ValueError(message)


def digest(content):
    return hashlib.sha256(content).hexdigest()


def repack(src, pdf, parent):
    report = pdf.read_bytes()
    check(report.startswith(b"%PDF-") and b"%%EOF" in report[-2048:], "请选择另存的 PDF 报告")
    check(re.fullmatch("计算机视觉26秋期末作业-[^-]+-[^-]+-.+", pdf.stem), "文件名需为 计算机视觉26秋期末作业-组长学号-组长姓名-专业.pdf")
    check(all(k not in pdf.stem for k in ("组长学号","组长姓名","待填")), "请使用已经填好组员信息并按要求命名的 PDF")
    check(pdf.suffix.lower() == ".pdf" and src.is_file(), "没有找到 PDF 或原始提交版 ZIP")
    parent.mkdir(exist_ok=True, parents=True)
    name = pdf.stem
    folder = parent/name
    check(not folder.exists(), "同名提交目录已存在。请先核实已有版本，以免覆盖。")
    old = TEMPLATE + ".pdf"
    new = name + ".pdf"
    with TemporaryDirectory(dir=parent, prefix="build-") as temp:
        t = Path(temp)
        zfile = t / (name+".zip")
        with zipfile.ZipFile(src) as z, zipfile.ZipFile(zfile,"x",compression=zipfile.ZIP_DEFLATED,compresslevel=7) as dst:
            hashes = json.loads(z.read(MANIFEST))
            check(len(z.namelist()) == len(hashes)+1 and set(z.namelist()) == (set(hashes)|{MANIFEST}), "原始包的目录与清单不一致")
            check(old in hashes and new not in hashes and "/" not in new and "\\" not in new, "报告名冲突")
            for n in sorted(hashes):
                data = z.read(n)
                check(digest(data)==hashes[n], "原始文件摘要错误 "+n)
                if n != old:
                    dst.writestr(n,data)
            del hashes[old]
            hashes[new] = digest(report)
            dst.writestr(new,report)
            dst.writestr(MANIFEST,json.dumps(dict(sorted(hashes.items())),ensure_ascii=False,indent=2))
        copyfile(pdf, t/new)
        with zipfile.ZipFile(zfile) as check_zip:
            check(check_zip.testzip() is None, "新文件校验失败")
            check(check_zip.read(new)==(t/new).read_bytes() and old not in check_zip.namelist(), "报告不同步")
            check(all(digest(check_zip.read(n))==d for n,d in hashes.items()),"新清单校验失败")
        folder.mkdir(exist_ok=False)
        for file in (t/new, zfile):
            os.replace(file,folder/file.name)
    return folder


if __name__=="__main__":
    try:
        if len(sys.argv)==2:
            file = sys.argv[1]
        else:
            from tkinter import Tk, filedialog
            root = Tk()
            root.withdraw()
            file = filedialog.askopenfilename(title="选择已填好并按课件要求命名的 PDF",filetypes=[("PDF 文件","*.pdf")])
            root.destroy()
        if not file:
            raise SystemExit(0)
        dest = repack(HERE/"course-submission.zip", Path(file).resolve(), HERE/"已填写")
        print("已更新并核对 PDF、ZIP 和文件摘要。提交前请复查首页与页数。文件已保存到", dest)
    except Exception as e:
        print("未生成新版本。",e)
        raise SystemExit(1)
