"""Build a fictional, interactive preview. Never read local reports or model settings."""

from datetime import datetime, timezone
from pathlib import Path

from scripts.briefing import page
from scripts.history import Report, identities


def preview():
    # A self-contained example that exercises the shipping reader and comparison code.
    samples = [
        (
            "沿河骑行道接通老车站，通勤少绕两公里",
            "河岸周报",
            17,
            "资讯",
            "沿河步道最后一段完成连接。骑车前往老车站的居民现在可以沿河直达，避开两处繁忙路口。",
        ),
        (
            "从菜市场到图书馆，三条适合周末慢骑的路线",
            "城南生活",
            19,
            "资讯",
            "三条路线都从早市出发，分别经过老桥、湿地和校园。最短的一条约四公里，终点有公共停车架。",
        ),
        (
            "慢行路网连通性与日常骑行时间的关系",
            "城市交通研究",
            18,
            "论文",
            "这份虚构研究用不同街区的通勤路线说明，评价骑行体验时，可以同时比较路程、等灯时间和坡度。",
        ),
        (
            "从一颗鲜果到一杯手冲，咖啡庄园开设采收体验课",
            "山谷手记",
            18,
            "资讯",
            "游客可以观察鲜果分拣、脱皮与晾晒过程。示范课最后安排了两种烘焙程度的对照品尝。",
        ),
        (
            "云南小粒咖啡风味地图上线，按海拔寻找喜欢的味道",
            "山谷手记",
            20,
            "资讯",
            "示例地图把产区、海拔和处理方式放在一起，让读者比较不同批次的风味记录。",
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
            f'<dialog id="sample{i}" aria-labelledby="sample{i}-title">'
            f'<div class="dhead"><b class="kind" data-k="{kind}">{kind}</b><span>{source} · {date}</span></div>'
            f'<h2 id="sample{i}-title">{title}</h2><p>{body}</p>'
            f"<div class=\"dfoot\"><small>虚构原文示例，仅用于体验阅读站</small><button>返回简报</button></div></dialog>"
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
                "骑车去老车站，走新接通的沿河路能少绕两公里。周末从早市到图书馆有三条路可选，最短的一条约四公里。",
                "",
                [1, 2],
            )
        ],
        "云南咖啡": [
            (
                "庄园的采收课从挑鲜果开始。看完脱皮和晾晒，游客还能尝尝两种烘焙程度的咖啡。",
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
dialog{width:min(92vw,520px);padding:20px 24px 16px;background:var(--paper);color:var(--ink);border:1px solid var(--line);border-radius:16px;box-shadow:0 18px 48px #0b1f1f30}
dialog::backdrop{background:#0e262b80}
dialog .dhead{display:flex;align-items:center;gap:9px;font-size:13px;color:var(--soft)}
dialog h2{margin:10px 0 8px;font-size:20px;line-height:1.45}
dialog h2:before{display:none}
dialog p{margin:0 0 16px;line-height:1.85}
dialog .dfoot{display:flex;align-items:center;justify-content:space-between;gap:12px;padding-top:12px;border-top:1px solid var(--divide)}
dialog small{color:var(--faint);font-size:12px}
dialog button{flex:none}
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
