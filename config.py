# 全局配置
HMM_EVALUE = 1e-5
BLAST_EVALUE = 1e-10
# 数据库配置
DB_TYPE = "sqlite"  # 可选 mysql / sqlite
DB_PATH = "ubox_protein.db"
# 物种缩写
SPECIES_ABBR = "XX"
from Bio import SeqIO
import re


def parse_hmmsearch(hmm_out_file, evalue_cut=1e-5):
    """解析hmmsearch结果，筛选U-box蛋白ID"""
    target_ids = []
    with open(hmm_out_file, "r") as f:
        for line in f:
            if line.startswith("#"):
                continue
            parts = re.split(r"\s+", line.strip())
            if len(parts) < 5:
                continue
            try:
                evalue = float(parts[4])
                prot_id = parts[0]
                if evalue < evalue_cut:
                    target_ids.append(prot_id)
            except:
                continue
    return list(set(target_ids))


def extract_fasta(fasta_path, out_fasta, id_list):
    """根据ID列表提取蛋白序列"""
    with open(out_fasta, "w") as out:
        for record in SeqIO.parse(fasta_path, "fasta"):
            if record.id in id_list:
                SeqIO.write(record, out, "fasta")


if __name__ == "__main__":
    hmm_res = "hmmsearch_result.txt"
    raw_fasta = "all_protein.fasta"
    out_fasta = "ubox_candidate.fasta"

    id_list = parse_hmmsearch(hmm_res)
    extract_fasta(raw_fasta, out_fasta, id_list)
    print(f"筛选得到U-box候选蛋白：{len(id_list)} 个")
    from Bio.SeqUtils import ProtParam
    from Bio import SeqIO
    import pandas as pd


    def calc_protein_char(fasta_file):
        res = []
        for record in SeqIO.parse(fasta_file, "fasta"):
            seq = str(record.seq).replace("*", "")
            aa_len = len(seq)
            pp = ProtParam.ProteinAnalysis(seq)
            mw = pp.molecular_weight()
            pi = pp.isoelectric_point()

            res.append({
                "gene_id": record.id,
                "aa_length": aa_len,
                "molecular_weight": round(mw, 2),
                "pI": round(pi, 2)
            })
        df = pd.DataFrame(res)
        return df


    if __name__ == "__main__":
        df_char = calc_protein_char("ubox_candidate.fasta")
        df_char.to_excel("protein_physic.xlsx", index=False)
        print("理化性质计算完成")
        from sqlalchemy import create_engine, Column, Integer, String, Float, Text
        from sqlalchemy.ext.declarative import declarative_base
        from sqlalchemy.orm import sessionmaker
        import pandas as pd
        from config import DB_PATH

        # 1. 数据库连接
        engine = create_engine(f"sqlite:///{DB_PATH}")
        Base = declarative_base()
        Session = sessionmaker(bind=engine)
        session = Session()


        # 2. 定义数据表
        class UboxProtein(Base):
            __tablename__ = "ubox_protein"

            id = Column(Integer, primary_key=True, autoincrement=True)
            species = Column(String(50))
            gene_id = Column(String(50), unique=True, nullable=False)
            protein_id = Column(String(50))
            pub_name = Column(String(50))
            chromosome = Column(String(20))
            start_pos = Column(Integer)
            end_pos = Column(Integer)
            strand = Column(String(5))
            aa_length = Column(Integer)
            mw = Column(Float)
            pi = Column(Float)
            subcellular = Column(String(100))
            ubox_domain_range = Column(String(50))
            other_domains = Column(Text)
            go_annotation = Column(Text)
            kegg_annotation = Column(Text)


        # 3. 创建数据表
        Base.metadata.create_all(engine)


        # 4. 批量写入DataFrame数据
        def df_to_db(df, table_model):
            df.to_sql(
                name=table_model.__tablename__,
                con=engine,
                if_exists="append",
                index=False
            )


        if __name__ == "__main__":
            # 读取清洗后的数据表
            df = pd.read_excel("ubox_total_annot.xlsx")
            df_to_db(df, UboxProtein)
            print("U-box蛋白数据成功入库！")


            # 1. 根据基因ID查询
            def query_by_gene_id(gid):
                res = session.query(UboxProtein).filter(UboxProtein.gene_id == gid).first()
                return res


            # 2. 按结构域批量筛选
            def query_has_arm():
                res_list = session.query(UboxProtein).filter(
                    UboxProtein.other_domains.like("%ARM%")
                ).all()
                return res_list


            from django.db import models


            class UboxProtein(models.Model):
                species = models.CharField(max_length=50, verbose_name="物种")
                gene_id = models.CharField(max_length=50, unique=True, verbose_name="基因ID")
                protein_id = models.CharField(max_length=50, verbose_name="蛋白ID")
                pub_name = models.CharField(max_length=50, blank=True)
                chromosome = models.CharField(max_length=20, blank=True)
                start_pos = models.IntegerField(null=True, blank=True)
                end_pos = models.IntegerField(null=True, blank=True)
                strand = models.CharField(max_length=5, blank=True)
                aa_length = models.IntegerField(null=True)
                mw = models.FloatField(null=True)
                pi = models.FloatField(null=True)
                subcellular = models.CharField(max_length=100, blank=True)
                ubox_domain_range = models.CharField(max_length=50, blank=True)
                other_domains = models.TextField(blank=True)
                go_annotation = models.TextField(blank=True)
                kegg_annotation = models.TextField(blank=True)

                class Meta:
                    verbose_name = "Ubox蛋白数据库"
                    verbose_name_plural = verbose_name