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
                "沿河新路缩短了去车站的通勤距离。想在周末试骑，可以先看从早市出发的三条慢骑路线。",
                "出发前请确认沿线开放时间。",
                [1, 2],
            )
        ],
        "云南咖啡": [
            (
                "风味地图适合比较不同产区，庄园体验课则能让人了解咖啡果如何变成杯中的咖啡。",
                "课程开放日期和预约方式尚未公布。",
                [4, 5],
            )
        ],
    }
    data = page({"城市骑行": rows[:3], "云南咖啡": rows[3:]}, notes=notes, baseline=baseline, days=30)
    data = data.replace("我的专题简报", "阅读站体验版").replace(
        "点击标题查看原文。", "全部内容均为虚构示例，点击标题试读。"
    )
    start = data.index("<time>")
    data = data[:start] + '<a href="./">← 返回下载页</a>' + data[data.index("</time>") + 7 :]
    data = data.replace(
        "仅保存在本机 · 日期来自公开索引，内容未经独立核验", "仅供体验 · 示例离线生成，不调用模型或检索服务"
    )
    data = data.replace(" · OpenAlex", "").replace("AI 导读</strong>", "AI 导读示例</strong>")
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
