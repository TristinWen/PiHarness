from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from piharness.table_evidence import profile


class TableEvidenceTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))

    def write(self, name, text, encoding="utf8"):
        path = self.root / name
        path.write_text(text, encoding=encoding)
        return path

    def test_exact_values_and_key_alignment(self):
        left = self.write("orders.csv", "Sku,price\n001,0.1\n02,0.2\n003,1.3\n", "utf-8-sig")
        right = self.write("paid.tsv", "SKU\tsettled\n003\t1.2\n001\t0.1\n04\t0.5\n", "utf-16")
        text = profile(right, left)
        for term in ("sum(price)=1.6", "sum(settled)=1.8", "total delta=-0.2", "shared delta=0.1",
                     "left-only 02 price=0.2", "right-only 04 settled=0.5", "003: price=1.3, settled=1.2",
                     "shared sum=1.4", "shared sum=1.3", "changed=1"):
            self.assertIn(term, text)

    def test_separate_unmatched_records_from_shared_differences(self):
        a = self.write("orders.csv", "id,amount\nA01,30\nA02,45\nA03,70\nA04,15\nA05,40")
        b = self.write("receipts.csv", "id,paid\nA04,15\nA01,30\nA03,50\nA06,10\nA05,40")
        for report in (profile(a, b), profile(b, a)):
            for value in ("sum(amount)=200", "shared sum=135", "A02 amount=45", "A06 paid=10", "=65;"):
                self.assertIn(value.rstrip(";"), report)

    def test_no_guessing_or_many_to_many_matches(self):
        left = self.write("a.csv", "id,sku,n\n1,x,5\n2,y,8")
        for data in ["id,sku,n\n1,x,3", "id,n\n1,2\n1,2", "id,n\n,1", "price,n\n2,4"]:
            right = self.write("b.csv", data)
            self.assertIn("No alignment", profile(right, left))
            self.assertNotIn("candidate key=", profile(right))
        dup = profile(self.write("dup.csv", "id,n\n1,2\n1,2"))
        self.assertIn("duplicate rows=1", dup)
        self.assertIn("id duplicates=1", dup)

    def test_draft_is_cross_checked_in_either_order_and_never_echoed(self):
        left = self.write("orders.csv", "id,price\nA01,30\nA02,45\nA03,70\nA04,15\nA05,40")
        right = self.write("paid.csv", "id,paid\nA04,15\nA01,30\nA03,50\nA06,10\nA05,40")
        draft = self.write("result.md", "Confidential report. A03 A06\n200 - 125 = 75")
        for proof in (profile(left, right, draft), profile(right, left, draft)):
            self.assertIn("Absent exception IDs: A02", proof)
            self.assertIn("135, 65", proof)
            self.assertNotIn("Confidential", proof)
        draft = self.write("result.md", "A02 A03 A06\n200 - 135.00 = 65")
        self.assertNotIn("Check draft.", profile(left, right, draft))
        draft = self.write("result.md", "A02 A03 A06\n200 - 135.00 = 65\n匹配实收总额 175，欠款合计 65")
        self.assertTrue(profile(left, right, draft).startswith("Check draft. Totals not found"))
        self.assertIn("175", profile(right, left, draft))
        draft = self.write("result.md", "A02 A03 A06\n完全匹配 85，含部分匹配合计 135，200 - 135 = 65")
        proof = profile(left, right, draft)
        self.assertNotIn("Check draft.", proof)
        self.assertIn("paid=85+50=135", proof)

    def test_single_file_exact_and_quoted(self):
        source = self.write("库存.csv", '编号,金额,描述\nA,0.1,"x,y"\nB,0.2,"a\nb"\n', "gb18030")
        result = profile(source)
        self.assertIn("candidate key=编号", result)
        self.assertIn("sum(金额)=0.3", result)
        self.assertNotIn("x,y", result)
        self.assertIn("rows=2", result)

    def test_invalid_shape_and_size_do_not_produce_partial_totals(self):
        for text in ("", "id,,n\na,b,1", "id,ID\n1,2", 'id,n\n1,"oops', "id,n\n1,2\n3",
                     "id,n\n1,2,3", "id,n\n" + "1,2\n" * 20001, "a" * (2**21 + 1)):
            self.assertIn("unavailable", profile(self.write("bad.csv", text)))

    def test_omit_credentials_untrusted_values_and_cap_output(self):
        left = self.write("a.csv", "id,password,n\nsk-PrivateKeyTest,9999,3\n=cmd,8888,4")
        right = self.write("b.csv", "id,n\nA,1")
        result = profile(right, left)
        for secret in ("9999", "8888", "PrivateKeyTest", "=cmd"):
            self.assertNotIn(secret, result)
        self.assertLessEqual(len(profile(self.write("many.csv",
            ",".join("n" + str(i) for i in range(64)) + "\n" + ",".join(["3"*48] * 64)))), 2000)
