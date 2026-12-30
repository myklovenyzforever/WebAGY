"""Bounded text extraction. Never launch Office, follow links, recalculate formulas or write ZIP members."""
from io import BytesIO
import re
import zipfile
from xml.etree import ElementTree as ET
from .guard import Fault,require

LIMIT=12*1024*1024
TAG=lambda x:x.tag.rsplit("}",1)[-1]


def extract(data,name):
    try:
        with zipfile.ZipFile(BytesIO(data)) as z:
            members=z.infolist()
            require(len(members)<=4000 and len({m.filename for m in members})==len(members),
                    "OFFICE","文档条目过多或存在重名条目")
            names={m.filename for m in members}
            consumed=0
            def xml(member):
                nonlocal consumed
                size=z.getinfo(member).file_size
                consumed+=size
                require(consumed<=LIMIT and size<=8*1024*1024,"SIZE","提取的文档文本过大")
                with z.open(member) as stream:
                    blob=stream.read(size+1)
                require(len(blob)==size and b"\0" not in blob and b"<!DOCTYPE" not in blob and b"<!ENTITY" not in blob,
                        "OFFICE","文档包含不支持的 XML 声明")
                return ET.fromstring(blob.decode("utf-8-sig"))
            def text(node):
                return "".join(t.text or "" for t in node.iter() if TAG(t)=="t")
            out=[]
            if name.lower().endswith(".docx"):
                out=[text(n) for n in xml("word/document.xml").iter() if TAG(n)=="p"]
            elif name.lower().endswith(".pptx"):
                slides=sorted((int(m[1]),m[0]) for path in names if (m:=re.fullmatch(r"ppt/slides/slide(\d{1,5})\.xml",path)))
                for i,slide in slides:
                    node=xml(slide)
                    if node.get("show")=="0":continue
                    out.append(f"--- slide {i} ---")
                    out.extend(text(n) for n in node.iter() if TAG(n)=="p")
            else:
                shared=[text(n) for n in xml("xl/sharedStrings.xml") if TAG(n)=="si"] if "xl/sharedStrings.xml" in names else []
                rels={n.get("Id"):n.get("Target","") for n in xml("xl/_rels/workbook.xml.rels") if n.get("TargetMode")!="External"}
                chars=0
                for sheet in xml("xl/workbook.xml").iter():
                    if TAG(sheet)!="sheet" or sheet.get("state","visible")!="visible":continue
                    rid=next((v for k,v in sheet.attrib.items() if k.endswith("}id")),None)
                    target=rels.get(rid,"").removeprefix("/xl/")
                    if not re.fullmatch(r"worksheets/sheet\d{1,5}\.xml",target):continue
                    out.append("--- "+sheet.get("name","sheet")+" ---")
                    for row in xml("xl/"+target).iter():
                        if TAG(row)!="row" or row.get("hidden") in ("true","1"):continue
                        items=[]
                        for cell in row:
                            if TAG(cell)!="c":continue
                            val=next((x.text or "" for x in cell if TAG(x)=="v"),"")
                            if cell.get("t")=="s":
                                require(val.isdigit() and int(val)<len(shared),"OFFICE","单元格索引无效")
                                val=shared[int(val)]
                            if cell.get("t")=="inlineStr":val=text(cell)
                            chars+=len(val)+len(cell.get("r",""))+2
                            require(chars<=2*1024*1024,"SIZE","工作表内容过大")
                            items.append(cell.get("r","")+"="+val)
                        out.append("\t".join(items))
            value="\n".join(out)
            require(value.strip() and len(value)<=2*1024*1024,"OFFICE","未提取到可用的文档正文，或超过上限")
            return value
    except Fault:raise
    except Exception:raise Fault("OFFICE","文档损坏、已加密或格式不支持") from None
