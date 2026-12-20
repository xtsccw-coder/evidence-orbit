"""Build a fictional, interactive preview. Never read local reports or model settings."""

from datetime import datetime, timezone
from pathlib import Path

from scripts.briefing import page
from scripts.history import Report, identities


def preview():
    # A self-contained example that exercises the shipping reader and comparison code.
    samples = [
        (
            "沿河骑行道通到老车站了",
            "河岸周报",
            17,
            "资讯",
            "以前从河西骑到老车站，要绕过两个大路口。新开通的这段路紧贴河岸，从桥下穿过去，单程少骑两公里。",
        ),
        (
            "早市到图书馆，周末骑哪条路？",
            "城南生活",
            19,
            "资讯",
            "赶时间就走老桥，四公里到图书馆。想看水鸟，沿湿地多骑两公里。第三条穿过大学城，路边有两家修车铺。三条路的终点都能停车。",
        ),
        (
            "骑车上班，等红灯占了多少时间？",
            "城市交通研究",
            18,
            "论文",
            "研究小组请骑车通勤的人记录两段时间，一段在路上骑，另一段停下来等灯。两条路同样长，经过的路口数量却能差一倍。",
        ),
        (
            "云南咖啡庄园开放采收课，游客能跟着挑鲜果",
            "山谷手记",
            18,
            "资讯",
            "第一课在树下。先挑出熟透的红果，再去晾晒场看果皮怎么剥。收工前，老师会用同一批豆子冲两壶咖啡，一壶浅烘，一壶深烘。",
        ),
        (
            "一张地图，查到云南咖啡豆的产地和处理方法",
            "山谷手记",
            20,
            "资讯",
            "在地图上点开一座庄园，能查到种植海拔，还能看到这一批豆子用了水洗还是日晒。选两批豆子，就能把杯测记录并排看。",
        ),
    ]
    rows = []
    details = []
    for i, (title, source, day, kind, body) in enumerate(samples, 1):
        date = f"2026-06-{day}"
        rows.append(
            {
                "title": title,
                "source": source,
                "date": date,
                "stamp": datetime.fromisoformat(date).replace(tzinfo=timezone.utc).timestamp(),
                "url": f"https://example.org/{i}",
                "channel": "OpenAlex" if kind == "论文" else "",
            }
        )
        details.append(
            f'<dialog id="sample{i}"><strong>虚构原文示例 · {source}</strong><h2>{title}</h2><p>{body}</p><button>返回简报</button></dialog>'
        )
    baseline = Report(
        Path("."),
        "2026-06-18 09:00",
        (),
        2,
        30,
        frozenset(k for i in (0, 3) for k in identities(rows[i]["title"], rows[i]["url"])),
        False,
    )
    notes = {
        "城市骑行": [
            (
                "从河西去老车站，沿河走能少骑两公里。周末从早市骑去图书馆，过老桥最近，走湿地那条路能看水鸟。",
                "",
                [1, 2],
            )
        ],
        "云南咖啡": [
            (
                "同一批豆子，浅烘和深烘喝起来差多少？庄园的采收课最后会冲两壶，让游客自己尝。",
                "",
                [4],
            )
        ],
    }
    data = page(
        {"城市骑行": rows[:3], "云南咖啡": rows[3:]}, notes=notes, baseline=baseline, days=30, demo=True
    )
    data = data.replace(" · OpenAlex", "")
    for i in range(1, len(rows) + 1):
        data = data.replace(
            f'href="https://example.org/{i}" target="_blank" rel="noopener noreferrer"',
            f'href="#sample{i}" data-demo="sample{i}"',
        )
    return (
        data.replace("</main>", "".join(details) + "</main>")
        .replace(
            "</style>",
            """
dialog{width:min(90%,500px);padding:25px;background:var(--paper);color:var(--ink);border:0;border-radius:15px}
dialog::backdrop{background:#0e262b88}
</style>""",
        )
        .replace(
            "</body>",
            """<script>
for(const a of document.querySelectorAll('[data-demo]')){
 a.addEventListener('click',e=>{
  e.preventDefault();
  document.getElementById(a.dataset.demo).showModal();
 });
}
for(const dialog of document.querySelectorAll('dialog')){
 dialog.querySelector('button').addEventListener('click',()=>dialog.close());
}
</script></body>""",
        )
    )


if __name__ == "__main__":
    Path("public").mkdir(exist_ok=True)
    Path("public/demo.html").write_text(preview(), encoding="utf-8")
