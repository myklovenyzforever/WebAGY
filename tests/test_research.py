import io
import math
import json
import unittest

from pypdf import PdfWriter
from pypdf.generic import DictionaryObject as D, NameObject as N, DecodedStreamObject

from webagy.engine import Engine
from webagy.guard import Fault, scan
from webagy.research import analyze, extract_pdf, run_worker
from .support import Fixture


class TestResearch(Fixture,unittest.TestCase):
    def test_table_numeric_exclusions(self):
        data=analyze("x.csv","x,y\n1,5\n2,NaN\n3,7\n4,inf\n5\n","table","x","y")
        self.assertEqual(data["ragged_rows_excluded"],1)
        self.assertEqual(data["columns"][1]["numeric"],2)
        self.assertEqual(data["columns"][1]["mean"],6)
        self.assertAlmostEqual(data["columns"][1]["sample_sd"],math.sqrt(2))
        self.assertEqual(data["plot"]["points"],[[1.0,5.0],[3.0,7.0]])

    def test_table_headers_and_missing(self):
        for raw in ("", "x,x\n1,2", "a,b\n1,2", "x,y\nu,v"):
            with self.assertRaises(Fault):
                analyze("x.csv",raw,"table","x","y")

    def test_sample_does_not_change_statistics(self):
        data=analyze("x.tsv","time\tpressure_bar\n"+"\n".join(f"{i}\t{i}" for i in range(201)),
                    "table","time","pressure_bar")
        self.assertEqual(data["columns"][1]["mean"],100)
        self.assertEqual(data["plot"]["paired"],201)
        self.assertEqual(len(data["plot"]["points"]),80)
        self.assertTrue(data["plot"]["sampled"])

    def test_raspa_original_quantity_and_units(self):
        r=Engine(self.s).call("analyze_file",self.a,checkpoint_ref=self.ca,kind="raspa",path="raspa.output")
        self.assertEqual([x["component"] for x in r["loadings"]],["methane","ethane"])
        self.assertEqual([x["unit"] for x in r["conditions"]],["K","Pa"])
        self.assertEqual(r["loadings"][1]["reported_plus_minus"],.027)
        self.assertEqual(r["loadings"][0]["quantity"],"absolute")
        self.assertEqual(r["loadings"][0]["unit"],"mol/kg framework")
        self.assertNotIn("selectivity",r)

    def test_lammps_blocks_last(self):
        log="Step Temp Press\n0 400 0.9\n1 380 1\nLoop time\nStep Temp Press\n0 300 1\n1 302 1.1\n2 nan 1.3\nLoop time\n"
        result=analyze("log.lammps",log,"lammps","Step","Temp")
        self.assertEqual(result["blocks"],2)
        self.assertEqual(result["mean"],301)
        self.assertEqual(result["first_line"],6)
        self.assertEqual(result["excluded_pairs"],1)
        self.assertNotIn("K",result["columns"])

    def test_xvg_no_join_restarts(self):
        xvg='@ xaxis label "Time (ps)"\n@ s0 legend "Energy"\n0 2\n1 3\n&\n1 -5\n2 -7\n0 -9'
        r=analyze("energy.xvg",xvg,"xvg")
        self.assertFalse(r["x_monotonic"])
        self.assertEqual(r["plot"]["x"],"Time (ps)")
        self.assertEqual(r["mean"],-7)
        self.assertEqual(r["blocks"],2)

    def test_prediction_errors(self):
        d=analyze("fit.csv","E_ref,E_model\n1,2\n2,2\n3,2\nNaN,2\n","errors","E_ref","E_model")
        self.assertEqual(d["excluded"],1)
        self.assertEqual(d["r2"],0)
        self.assertEqual(d["bias"],0)
        self.assertAlmostEqual(d["mae"],2/3)
        self.assertAlmostEqual(d["rmse"],math.sqrt(2/3))
        c=analyze("fit.csv","r,p\n1,2\n1,4\n","errors","r","p")
        self.assertIsNone(c["r2"])

    def test_pdf_extract_page_boundaries(self):
        writer=PdfWriter()
        for i in range(2):
            p=writer.add_blank_page(width=540,height=480)
            p[N("/Resources")]=D({N("/Font"):D({N("/F1"):D(
                {N("/Type"):N("/Font"),N("/Subtype"):N("/Type1"),N("/BaseFont"):N("/Helvetica")})})})
            stream=DecodedStreamObject()
            stream.set_data(b"BT /F1 12 Tf 36 300 Td (Synthetic fixture. DOI 10.0000/demo) Tj ET")
            p[N("/Contents")]=writer._add_object(stream)
        root=self.home/"papers";root.mkdir()
        with (root/"paper.pdf").open("wb") as f:
            writer.write(f)
        snap=scan(root,include_pdf=True,allow_test_root=True)
        d=analyze("paper.pdf.txt",snap.files["paper.pdf.txt"],"paper")
        self.assertEqual(d["pages"],2)
        self.assertEqual(d["doi_candidates"],["10.0000/demo"])

    def test_malformed_pdf_does_not_enter_store(self):
        with self.assertRaises(Fault):
            extract_pdf(b"this is not a PDF")

    def test_parse_only_never_runs_module(self):
        path=self.home/"danger.txt"
        program="open("+repr(str(path))+",'w').write('bad')\n"
        result=run_worker("syntax",json.dumps({"a.py":program,"b.py":"def no(: pass"}).encode())
        self.assertEqual(result["passed"],1)
        self.assertFalse(path.exists())
        with self.assertRaises(Fault):
            run_worker("pressure",json.dumps({"p.py":"def pa_to_bar(x): return "+program}).encode())
        self.assertFalse(path.exists())
