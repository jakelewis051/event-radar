"""Conservative schema.org HTML microdata extraction, standard library only."""
from html.parser import HTMLParser
import re
class Node:
    def __init__(self,tag='',attrs=()): self.tag=tag; self.a=dict(attrs); self.children=[]
    def text(self): return ' '.join(' '.join(x.text() if isinstance(x,Node) else x for x in self.children).split())
class Tree(HTMLParser):
    def __init__(self): super().__init__(); self.root=Node(); self.stack=[self.root]
    def handle_starttag(self,t,a):
        n=Node(t,a); self.stack[-1].children.append(n)
        if t not in {'area','base','br','col','embed','hr','img','input','link','meta','param','source','track','wbr'}: self.stack.append(n)
    def handle_startendtag(self,t,a): self.handle_starttag(t,a); self.handle_endtag(t)
    def handle_endtag(self,t):
        for i in range(len(self.stack)-1,0,-1):
            if self.stack[i].tag==t: del self.stack[i:]; break
    def handle_data(self,d): self.stack[-1].children.append(d)
def nodes(n):
    for c in n.children:
        if isinstance(c,Node): yield c; yield from nodes(c)
def item(n):
    out={'@type':n.a.get('itemtype','').split('/')[-1]}
    def visit(parent):
        for c in parent.children:
            if not isinstance(c,Node): continue
            props=c.a.get('itemprop','').split(); scoped='itemscope' in c.a
            if props:
                v=item(c) if scoped else next((c.a[k] for k in ('content','datetime','href','src','value') if k in c.a),c.text())
                for p in props: out.setdefault(p,v)
            if not scoped: visit(c)
    visit(n); return out
def microdata(html):
    t=Tree(); t.feed(html)
    return [item(n) for n in nodes(t.root) if 'itemscope' in n.a and re.search(r'(?:^|/)\w*Event$',n.a.get('itemtype',''))]
