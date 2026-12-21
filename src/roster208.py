"""Fixed, reversible roster for the 200 campaign. Indices are original command owners."""
# Owner, position in formation, stock role, replacement role.
CAST=(
    (2,1,300,4029), (3,1,75,4046), (5,1,62,4026),
    (12,1,289,348), (15,1,48,346), (15,2,219,345), (16,1,302,347), (16,2,301,345),
    (13,0,38,4049), (18,0,47,4161), (19,0,50,4162), (25,0,311,183),
    (33,0,108,4163), (35,0,228,14),
)
# Version one remains readable so an older plan or journal can be restored.
FIELD_CAST=tuple((i,j,old,{3:346,5:94,25:4128}.get(i,new))
                 for i,j,old,new in CAST)+(
    (4,1,262,4164), (24,0,321,4165), (26,0,319,4166),
)
# Keep both earlier rosters intact for saved plans and frozen battle snapshots.
# Slot 24 releases 陳琳 first. He joins 袁紹, freeing 郭圖 for event 138.
GUO_TU_CAST=tuple(row for row in FIELD_CAST if row[0]!=35)+(
    (12,3,71,321), (35,0,228,71),
)
VERSIONS={1:CAST,2:FIELD_CAST,3:GUO_TU_CAST}
def replace_campaign(plan,roles,deputies,version=1):
    table=VERSIONS.get(version)
    if not table or plan.scene.index!=208 or any(plan.rows[i][12+2*j]!=old for i,j,old,new in table):
        raise ValueError('官渡史實部署需要原有武將位置')
    for i,j,old,new in table:
        if new not in deputies:
            if new not in roles or new in plan.occupied:raise ValueError('官渡史實武將重複或缺失')
            plan.occupied.add(new)
            if new<41 and new not in plan.original_roles and new not in plan.appearance_order:
                plan.appearance_order.append(new)
        plan.rows[i][12+2*j]=new
        plan.occupied.discard(old)
    plan.guandu=True
