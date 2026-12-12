#!/usr/bin/env python3
"""Compile the patch's actual DNS-query guard against resolver stubs; no DNS traffic.

Upstream Libinfo owns dr_query (one resolver state per query); the patch adds
only the RCLOL_CDN_IPV4_ONLY guard at its top, so that guard is compiled inside
a stub dr_query whose resolver call answers 42.
"""
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

root = Path(__file__).resolve().parents[1]
patch = (root / 'patches/Libinfo.patch').read_text()
added = '\n'.join(line[1:] for line in patch.splitlines() if line.startswith('+') and not line.startswith('+++'))
guard = re.search(r'\tconst char \*ipv4_only = getenv\("RCLOL_CDN_IPV4_ONLY"\);\n.*?\t\treturn -1;', added, re.S)
if not guard or not re.search(r'^@@ .*@@ dr_query\(', patch, re.M):
    raise SystemExit('dr_query CDN guard missing from patch')
dr_query = ('static int\ndr_query(const char *name, int class, int type, unsigned char *answer, int anslen)\n{\n'
            '\tstruct __res_state state;\n' + guard.group() + '\n' +
            '\tres_ninit(&state);\n\tint l = res_nquery(&state, name, class, type, answer, anslen);\n'
            '\tres_ndestroy(&state);\n\treturn l;\n}\n')
source = r'''
#include <stdlib.h>
#include <string.h>
#include <strings.h>
#include <stdio.h>
#define ns_t_a 1
#define ns_t_aaaa 28
struct __res_state {int unused;};
static int res_ninit(struct __res_state *s) {return 0;}
static int res_nquery(struct __res_state *s,const char *n,int c,int t,unsigned char *a,int l) {return 42;}
static void res_ndestroy(struct __res_state *s) {}
''' + dr_query + r'''
#define EXPECT(host,type,result) do { if(dr_query(host,1,type,0,0)!=(result)) {fprintf(stderr,"FAIL %s\n",host);return 1;} } while(0)
int main(void) {
 unsetenv("RCLOL_CDN_IPV4_ONLY");
 EXPECT("lol.dyn.riotcdn.net",ns_t_aaaa,42);
 setenv("RCLOL_CDN_IPV4_ONLY","1",1);
 EXPECT("lol.dyn.riotcdn.net",ns_t_aaaa,-1);
 EXPECT("LOL.SECURE.DYN.RIOTCDN.NET",ns_t_aaaa,-1);
 EXPECT("lol.dyn.riotcdn.net",ns_t_a,42);
 EXPECT("example.com",ns_t_aaaa,42);
 EXPECT("riotcdn.net.example.com",ns_t_aaaa,42);
 EXPECT("notriotcdn.net",ns_t_aaaa,42);
 setenv("RCLOL_CDN_IPV4_ONLY","0",1);
 EXPECT("lol.dyn.riotcdn.net",ns_t_aaaa,42);
 puts("CDN_DNS_OFFLINE pass=1 opt_out=1 other_domains_preserved=1");
 return 0;
}
'''
compiler = shutil.which('cc') or shutil.which('clang')
if not compiler:
    raise SystemExit('A native C compiler is required')
with tempfile.TemporaryDirectory(prefix='riot-cdn-dns-check-') as directory:
    folder = Path(directory)
    (folder / 'check.c').write_text(source)
    subprocess.run([compiler, str(folder / 'check.c'), '-o', str(folder / 'check')], check=True)
    subprocess.run([str(folder / 'check')], check=True)
