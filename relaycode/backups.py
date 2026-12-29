"""Private, opt-in Git history of swarm files only, outside the working tree."""
import os
import subprocess
import tempfile
from .project import digest

def checkpoint(team):
    base=team.p.home/"backups"
    base.mkdir(mode=0o700,exist_ok=True)
    repo=base/(digest(str(team.p.root))+".git")
    env=dict(PATH=os.environ.get("PATH",""),HOME=str(base),GIT_CONFIG_NOSYSTEM="1",
             GIT_AUTHOR_NAME="RelayCode",GIT_COMMITTER_NAME="RelayCode",
             GIT_AUTHOR_EMAIL="local@localhost",GIT_COMMITTER_EMAIL="local@localhost")
    def git(*args,data=b""):
        proc=subprocess.run(["git","-c","core.hooksPath=/dev/null",*args],cwd=base,
                            input=data,env=env,capture_output=True,timeout=20)
        if proc.returncode:
            raise ValueError("Git snapshot failed. Check Git availability and backup directory.")
        return proc.stdout.decode().strip()
    if not repo.exists():
        git("init","--bare","--template=",str(repo))
    env["GIT_DIR"]=str(repo)
    ref="refs/heads/swarm"
    with tempfile.TemporaryDirectory(dir=base) as tmp:
        env["GIT_INDEX_FILE"]=tmp+"/index"
        git("read-tree","--empty")
        count=0
        for f in team.g["jobs"]:
            path=team.p.path(f)
            if not path.exists():
                continue
            obj=git("hash-object","-w","--stdin",data=path.read_bytes())
            git("update-index","--add","--cacheinfo","100644",obj,f)
            count+=1
        if not count:
            print("No existing files to checkpoint.")
            return
        tree=git("write-tree")
        parent=git("for-each-ref","--format=%(objectname)",ref)
        args=["-p",parent] if parent else []
        commit=git("commit-tree",tree,*args,"-m","Swarm checkpoint")
        git("update-ref",ref,commit,parent)
        team.g["checkpoint"]=commit
        team.p.save()
        print("Git backup •",repo,commit)
