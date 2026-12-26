#!/usr/bin/env python3
"""Fetch pinned Darling sources and apply each patch to its owning repository."""
import argparse,hashlib,json,os,subprocess,tempfile,sys
from pathlib import Path
# --check-only must not create import caches in the source package either.
sys.dont_write_bytecode=True
from common import ROOT,render
from patchseries import combined_path,component_patch_text,component_patches,is_series
p=argparse.ArgumentParser(description=__doc__)
p.add_argument('--source',type=Path,default=ROOT/'build/darling-src')
p.add_argument('--jobs',type=int,default=4,help='parallel submodule fetches and patch checks')
p.add_argument('--check-only',action='store_true',help='validate against temporary base indexes, without changing existing source')
a=p.parse_args();source=a.source.resolve();manifest=json.loads((ROOT/'upstream/manifest.json').read_text())
def git_environment(index=None):
    """Select repositories explicitly while retaining transport/auth/config settings."""
    locations=('GIT_DIR','GIT_WORK_TREE','GIT_COMMON_DIR','GIT_INDEX_FILE',
               'GIT_OBJECT_DIRECTORY','GIT_ALTERNATE_OBJECT_DIRECTORIES',
               'GIT_PREFIX','GIT_INTERNAL_SUPER_PREFIX','GIT_IMPLICIT_WORK_TREE',
               'GIT_NAMESPACE','GIT_SHALLOW_FILE','GIT_GRAFT_FILE','GIT_QUARANTINE_PATH')
    env={key:value for key,value in os.environ.items() if key not in locations}
    if index is not None:env['GIT_INDEX_FILE']=str(index)
    # Parallelize working-tree writes (~10 GB of files); -c on the parent would
    # not reach the child git processes, so it travels as GIT_CONFIG_* instead.
    if 'GIT_CONFIG_COUNT' not in env:
        env.update(GIT_CONFIG_COUNT='1',GIT_CONFIG_KEY_0='checkout.workers',
                   GIT_CONFIG_VALUE_0=str(min(8,os.cpu_count() or 1)))
    return env

def git_run(args,**kwargs):
    kwargs.setdefault('env',git_environment())
    return subprocess.run(args,**kwargs)

def git_output(args,**kwargs):
    kwargs.setdefault('env',git_environment())
    return subprocess.check_output(args,**kwargs)

def run(args,**kwargs):return git_run(args,check=True,**kwargs)
# The pinned darling-swift .lfsconfig points at git-lfs.darlinghq.org, which has stalled fetches; GitHub
# still serves its objects. Rewrite only that endpoint: a plain lfs.url override reaches every submodule
# of a recursive update, and darling-icu keeps its LFS objects on git-lfs.darlinghq.org alone.
LFS_URL=('url.https://github.com/darlinghq/darling-swift.git/info/lfs.insteadOf='
         'https://git-lfs.darlinghq.org/lubos/darling-swift')
# Without these, a checkout writes Git LFS pointer text where a real dylib belongs, which links but crashes.
LFS_FILTERS=['-c','filter.lfs.required=true','-c','filter.lfs.smudge=git-lfs smudge -- %f',
             '-c','filter.lfs.process=git-lfs filter-process','-c','filter.lfs.clean=git-lfs clean -- %f']
LFS_POINTER=b'version https://git-lfs.github.com/spec/v1\n'
# Submodules no CMake target ever references (WebCore, xcbuild and glut are
# commented out upstream): fetching them costs download time and a multi-GB
# checkout for nothing. Since ecc27af9 TextEdit is built again, and the OpenAL
# framework (built from openal-soft) still links its headers into OpenAL. Component-gated submodules (gnutar,
# JavaScriptCore, bmalloc, language runtimes, legacy libressl, openjdk)
# are skipped in fetch_pathspecs unless enabled by RCLOL_DARLING_COMPONENTS or
# the RCLOL_SKIP_* overrides. mDNSResponder stays in the fetch because the
# generated SDK symlinks usr/include/dns_sd.h into it for libresolv. WTF stays
# too: the tracked src/softlinking/include/SoftLinking/WeakLinking.h links into
# it, and vim, configd and mDNSResponder include that header (issue #404).
# ruby also stays whenever COMPONENT_dev_gui_common is enabled (including the
# default cli,gui_frameworks,gui_stubs set) because vim builds if_ruby.c
# unconditionally against src/external/vim/darling/submodules/ruby, which links
# into src/external/ruby. Set RCLOL_FETCH_ALL_SUBMODULES=1 to restore a full fetch.
SUBMODULE_SKIP_FETCH=('src/external/WebCore','src/external/xcbuild',
                      'src/external/glut')
def fetch_pathspecs(checkout):
    """Positive pathspecs limiting `submodule update --init` to used submodules."""
    result=git_run(['git','-C',str(checkout),'config','--file','.gitmodules','--get-regexp',
                    r'^submodule\..*\.path$'],text=True,capture_output=True)
    # Exit 1 simply means no submodules are configured; anything else is real.
    if result.returncode not in (0,1):result.check_returncode()
    paths=[]
    for line in result.stdout.splitlines():
        fields=line.split(None,1)
        if len(fields)==2:paths.append(fields[1].strip())
    if os.environ.get('RCLOL_FETCH_ALL_SUBMODULES')=='1' or not paths:return paths
    skip=set(SUBMODULE_SKIP_FETCH)
    raw_components=os.environ.get('RCLOL_DARLING_COMPONENTS') or 'cli,gui_frameworks,gui_stubs'
    tokens={item.strip().lower() for item in raw_components.replace(';',',').split(',') if item.strip()}
    if not ({'all','cli_extra'}&tokens):
        skip.add('src/external/gnutar')
    if not ({'all','jsc'}&tokens):
        skip.add('src/external/JavaScriptCore')
    if not ({'all','jsc','webkit'}&tokens):
        skip.add('src/external/bmalloc')
    if not ({'stock','all','python','cli_dev'}&tokens):
        skip.update(('src/external/python','src/external/python_modules','src/external/pyobjc'))
    ruby_components={'stock','all','ruby','cli_dev','cli_dev_gui_stubs',
                     'gui','gui_frameworks','gui_stubs',
                     'dev_gui_common','dev_gui_frameworks_common','dev_gui_stubs_common',
                     'webkit'}
    if not (ruby_components&tokens):
        skip.add('src/external/ruby')
    if not ({'stock','all','perl','cli_dev'}&tokens):
        skip.add('src/external/perl')
    if not ({'stock','all','python','ruby','cli_dev'}&tokens):
        skip.add('src/external/libffi')
    def cmake_off(name):
        value=(os.environ.get(name) or 'ON').strip().lower()
        return value in ('0','off','false','no','n','ignore','notfound') or value.endswith('-notfound')
    if not cmake_off('RCLOL_SKIP_LEGACY_LIBRESSL'):
        skip.update(('src/external/libressl-2.2.9','src/external/libressl-2.5.5','src/external/libressl-2.6.5'))
    if not cmake_off('RCLOL_SKIP_OPENJDK'):
        skip.add('src/external/openjdk')
    return [path for path in paths if path not in skip]
def submodules(checkout):
    out=git_run(['git','-C',str(checkout),'submodule','status','--recursive'],text=True,capture_output=True,check=True).stdout
    found=[]
    for line in out.splitlines():
        fields=line.split()
        if len(fields)<2:continue
        repo=checkout/fields[1]
        # A submodule that was not fetched has no .git; inspecting it would crash.
        if (repo/'.git').exists():found.append(repo)
    return found
def uses_lfs(repo):
    """Whether repo declares Git LFS filters or config (fail-closed on git error)."""
    if (Path(repo)/'.lfsconfig').exists():return True
    result=git_run(['git','-C',str(repo),'grep','-q','filter=lfs','--','*.gitattributes'],
                   stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    # Exit 0: LFS attribute present; exit 1: none found; anything else: fail closed.
    return result.returncode!=1
def pointers(repo):
    """Tracked files still checked out as LFS pointer text instead of their real content.

    The marker from `git lfs ls-files` is not enough: it reports * (object present)
    when the pointer text happens to be the same size as the object.
    """
    out=git_run(['git','-C',str(repo),'lfs','ls-files','--name-only'],text=True,capture_output=True,check=True).stdout
    found=[]
    for name in out.splitlines():
        try:
            with open(Path(repo,name),'rb') as handle:head=handle.read(200)
        except OSError:
            continue
        if head.startswith(LFS_POINTER) and b'\nsize ' in head:found.append(name)
    return found
def repair(checkout,repos=None):
    """An interrupted fetch leaves a submodule with a wiped index or pointer text and 'submodule update'
    treats both as up to date, so check every worktree before this checkout becomes the source tree."""
    from concurrent.futures import ThreadPoolExecutor
    if repos is None:repos=[checkout,*submodules(checkout)]
    def fix(repo):
        name=repo.relative_to(checkout) or '.'
        if repo!=checkout and git_run(['git','-C',str(repo),'status','--porcelain'],text=True,
                                             capture_output=True,check=True).stdout.strip():
            print(f'Repairing the interrupted checkout of {name}',flush=True)
            run(['git','-C',str(repo),'checkout','-f','HEAD'],stdout=subprocess.DEVNULL)
        if uses_lfs(repo) and pointers(repo):
            print(f'Fetching the Git LFS objects of {name} (pointer text is not a library)',flush=True)
            run(['git','-C',str(repo),'lfs','install','--local'],stdout=subprocess.DEVNULL)
            run(['git','-C',str(repo),*(['-c',LFS_URL] if 'swift' in name.parts else []),'lfs','pull'],
                stdout=subprocess.DEVNULL)
            if pointers(repo):return f'{name}: Git LFS objects are still missing; install git-lfs and run this again'
        return None
    failures=[]
    # Independent worktrees; a git inspection or fetch per worker saturates nothing.
    with ThreadPoolExecutor(max_workers=min(8,len(repos) or 1)) as pool:
        for failure in pool.map(fix,repos):
            if failure:failures.append(failure)
    if failures:raise SystemExit('\n'.join(failures))

def applies(repo,patch,reverse=False):
    return git_run(['git','-C',str(repo),'apply',*(['--reverse'] if reverse else []),'--check','-'],input=patch,text=True,
                          stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL).returncode==0
def replacement_changes(repo,old,patch):
    """Merge a base-derived old-to-new transition in a private index.

    Reverse matches can land in repeated context. The pinned base, rather than
    a reverse application to working files, defines both patch versions.
    """
    paths=set(git_output(['git','-C',str(repo),'diff','--name-only','-z','HEAD']).split(b'\0'))
    for text in (old,patch):
        stats=git_output(['git','-C',str(repo),'apply','--numstat','-z','-'],input=text.encode())
        paths.update(row.split(b'\t',2)[2] for row in stats.split(b'\0') if row)
    paths.discard(b'')
    with tempfile.TemporaryDirectory(prefix='darling-upgrade-index-') as tmp:
        env=git_environment(Path(tmp)/'index')
        trees=[]
        for text in (old,patch):
            run(['git','-C',str(repo),'read-tree','HEAD'],env=env)
            result=git_run(['git','-C',str(repo),'apply','--cached','--whitespace=nowarn','-'],
                input=text,text=True,env=env,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
            if result.returncode:return None
            trees.append(git_output(['git','-C',str(repo),'write-tree'],env=env,text=True).strip())
        transition=git_output(['git','-C',str(repo),'diff','--binary','--full-index',*trees],text=True)
        if not transition:return None
        run(['git','-C',str(repo),'read-tree','HEAD'],env=env)
        run(['git','-C',str(repo),'update-index','--add','--remove','-z','--stdin'],
            input=b'\0'.join(sorted(paths))+b'\0',env=env)
        before=git_output(['git','-C',str(repo),'write-tree'],env=env,text=True).strip()
        result=git_run(['git','-C',str(repo),'apply','--cached','--3way','--whitespace=nowarn','-'],
            input=transition,text=True,env=env,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        if result.returncode:return None
        after=git_output(['git','-C',str(repo),'write-tree'],env=env,text=True).strip()
        return git_output(['git','-C',str(repo),'diff','--binary','--full-index',before,after],text=True)

def prepare_patch(repo,patch,previous):
    already=applies(repo,patch,reverse=True)
    # A reverse check also succeeds on supersets of a patch. Look for obsolete
    # hunks even if a previous run has already recorded the new patch text.
    seen={hashlib.sha256(patch.encode()).digest()}
    for old in previous:
        fingerprint=hashlib.sha256(old.encode()).digest()
        if fingerprint in seen:continue
        seen.add(fingerprint)
        if not applies(repo,old,reverse=True):continue
        replacement=replacement_changes(repo,old,patch)
        if not replacement:continue
        print(f"Replacing an earlier patch in {repo}",flush=True)
        # One atomic apply: no worktree reversal or real-index checkout.
        run(['git','-C',str(repo),'apply','--whitespace=nowarn','-'],input=replacement,text=True)
        return
    if not already and applies(repo,patch):
        run(['git','-C',str(repo),'apply','--whitespace=nowarn','-'],input=patch,text=True)
        return
    if not already:
        raise SystemExit(f"{repo}: patch neither applies nor matches an earlier applied version; "
                         "the checkout has other edits. Commit or discard them, then run this again.")

# The rendered text of each patch as last applied, so a later version can revert exactly it.
applied=ROOT/'build/applied-patches'
def record_patch(component,patch):
    applied.mkdir(parents=True,exist_ok=True);(applied/Path(combined_path(component)).name).write_text(patch)

def history_texts(patch):
    """Historical versions of one patch, newest first, from one Git process.

    `git show commit:path` costs a process per version, and a no-op prepare ran
    more than five hundred of them: nearly as much CPU as the patch checks
    themselves. One `cat-file --batch` process answers all of them. A request and
    its answer are exchanged one at a time because holding every version at once
    would cost hundreds of megabytes for the largest patch.
    """
    commits=git_run(['git','-C',str(ROOT),'log','--format=%H','--',patch],
                    text=True,capture_output=True).stdout.split()
    if not commits:return
    process=subprocess.Popen(['git','-C',str(ROOT),'cat-file','--batch'],
                             stdin=subprocess.PIPE,stdout=subprocess.PIPE,env=git_environment())
    try:
        for commit in commits:
            process.stdin.write(f'{commit}:{patch}\n'.encode());process.stdin.flush()
            header=process.stdout.readline().split()
            if len(header)!=3:continue
            size=int(header[2]);body=process.stdout.read(size);process.stdout.read(1)
            if header[1]==b'blob':yield body.decode()
    finally:
        try:process.stdin.close()
        except OSError:pass
        process.stdout.close();process.wait()

def previous_patches(component):
    """Earlier applied versions of a component's patch: the recorded copy, then each version in this repository's history.

    A series component keeps the combined patch's name, so the history of the
    single file it was split from still describes a checkout prepared before.
    """
    recorded=applied/Path(combined_path(component)).name
    if recorded.exists():yield recorded.read_text()
    for text in history_texts(combined_path(component)):yield render(text)
if not (source/'.git').exists():
    if a.check_only:p.error('check-only requires an existing pinned source checkout')
    if source.exists():p.error('refusing non-checkout destination; choose an empty source path')
    source.parent.mkdir(parents=True,exist_ok=True)
    # Fetch the exact pin, not today's master. Publish only a complete checkout;
    # failed downloads are removed without touching an existing user checkout.
    with tempfile.TemporaryDirectory(prefix='darling-clone-',dir=source.parent) as temporary:
        checkout=Path(temporary)/'source'
        run(['git','init',str(checkout)])
        run(['git','-C',str(checkout),'remote','add','origin',manifest['upstream']])
        run(['git','-C',str(checkout),'fetch','--depth','1','origin',manifest['revision']])
        run(['git','-C',str(checkout),'checkout','--detach','FETCH_HEAD'])
        if git_run(['git','lfs','version'],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL).returncode:
            p.error('Git LFS is required to fetch the pinned sources; install git-lfs first')
        run(['git','-C',str(checkout),*LFS_FILTERS,'lfs','install','--local'],stdout=subprocess.DEVNULL)
        print('Initializing Darling submodules (large repositories/LFS assets may take a while)...',flush=True)
        pathspecs=fetch_pathspecs(checkout)
        for attempt in range(1,4):
            try:
                run(['git','-C',str(checkout),'-c',LFS_URL,*LFS_FILTERS,'submodule','update','--init','--recursive',
                     '--depth','1','--jobs',str(a.jobs),'--progress',*pathspecs])
                break
            except subprocess.CalledProcessError:
                if attempt==3:raise
                print(f'Submodule fetch interrupted (attempt {attempt}/3). Retrying...',flush=True)
        repair(checkout)
        checkout.rename(source)
else:
    # A checkout fetched by an older version (or by RCLOL_FETCH_ALL_SUBMODULES
    # arithmetic) can lack a required submodule; fetch only the missing ones and
    # never touch the submodules already checked out.
    if not a.check_only:
        checkout_id=hashlib.sha256(os.fsencode(source)).hexdigest()
        pending=ROOT/'build'/('pending-submodules-'+checkout_id+'.json')
        marked=set(json.loads(pending.read_text())) if pending.exists() else set()
        paths=fetch_pathspecs(source)
        missing=[path for path in paths if not (source/path/'.git').exists()]
        # A previous run interrupted mid-initialization left the marker behind;
        # those submodules need their fetch retried (and repaired) even when a
        # partial .git already exists.
        todo=sorted(set(missing)|(marked&set(paths)))
        if todo:
            print('Fetching missing submodules:',', '.join(todo),flush=True)
            pending.parent.mkdir(parents=True,exist_ok=True)
            pending.write_text(json.dumps(todo)+'\n')
            run(['git','-C',str(source),'-c',LFS_URL,*LFS_FILTERS,'submodule','update','--init','--recursive',
                 '--depth','1','--jobs',str(a.jobs),*todo])
            # Only the submodules this run touched; already initialized or
            # patched ones keep their state and are not inspected.
            touched=[]
            for path in todo:
                parent=source/path
                if (parent/'.git').exists():touched.extend([parent,*submodules(parent)])
            repair(source,repos=touched)
            pending.unlink()

# Each component owns its own worktree, so the patch checks and applies are
# independent: `git` locks only the repository it writes, and the earlier-version
# lookup reads this repository. Workers are capped like repair(): eight already
# saturates the Git processes, and a wider pool measured no faster.
def patch_jobs(value,cpu=None):
    try:value=int(value)
    except (TypeError,ValueError):return 1
    cpu=max(1,int(cpu if cpu is not None else (os.cpu_count() or 1)))
    return max(1,min(8,cpu,value))

def tree_after(repo,env,revision,patches):
    run(['git','-C',str(repo),'read-tree',revision],env=env)
    for label,text in patches:
        result=git_run(['git','-C',str(repo),'apply','--cached','--whitespace=nowarn','-'],
                       input=text,text=True,env=env,capture_output=True)
        if result.returncode:raise SystemExit(f"{label} does not apply after the patches before it in its series:\n{result.stderr}")
    return git_output(['git','-C',str(repo),'write-tree'],env=env,text=True).strip()

def check_series(repo,component,combined,env):
    """The combined text must build the same tree as the series applied in order."""
    one_by_one=tree_after(repo,env,component['revision'],[(label,render(text)) for label,text in component_patches(component)])
    together=tree_after(repo,env,component['revision'],[(component['series'],combined)])
    if one_by_one!=together:
        raise SystemExit(f"{component['series']}: the composed patch differs from the series applied in order")

def prepare_component(component):
    repo=source/component['path']
    patch=render(component_patch_text(component))
    if a.check_only:
        with tempfile.TemporaryDirectory(prefix='darling-patch-index-') as tmp:
            env=git_environment(Path(tmp)/'index')
            run(['git','-C',str(repo),'read-tree',component['revision']],env=env)
            run(['git','-C',str(repo),'apply','--cached','--check','--whitespace=nowarn','-'],input=patch,text=True,env=env)
            if is_series(component):check_series(repo,component,patch,env)
        return 'Checked '+component['path']
    prepare_patch(repo,patch,previous_patches(component))
    record_patch(component,patch)
    return 'Prepared '+component['path']

# Never reset someone else's checkout to make a patch apply. Check every pinned
# revision before a worker changes the tree, so a wrong checkout fails first.
for component in manifest['components']:
    repo=source/component['path']
    actual=git_output(['git','-C',str(repo),'rev-parse','HEAD'],text=True).strip()
    if actual!=component['revision']:raise SystemExit(f"Wrong revision for {component['path']}: expected {component['revision']}, got {actual}")
from concurrent.futures import ThreadPoolExecutor
with ThreadPoolExecutor(max_workers=patch_jobs(a.jobs)) as pool:
    for message in pool.map(prepare_component,manifest['components']):
        print(message,flush=True)
print('All',len(manifest['components']),'component patches validated' if a.check_only else 'component patches ready')
