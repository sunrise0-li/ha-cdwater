# Chengdu Water 成都自来水

[![hacs](https://img.shields.io/badge/HACS-Custom-41BDF5.svg)](https://github.com/hacs/integration)

非官方 Home Assistant 自定义集成：从成都市自来水有限责任公司（www.cdwater.com.cn）网上营业厅
查询水费欠费、**预付费余额**和近一年缴费明细，无需账号密码，只要 9 位用户号。

原理：模拟网上营业厅"户号+汉字验证码"查费流程。验证码是 2 个汉字 BMP 图片，识别由
**独立 OCR sidecar 容器**（cdwater-ocr，内置 ddddocr beta 模型）完成，集成本体零 pip 依赖。

> 为什么 OCR 要独立容器？HA 官方容器是 musl/Alpine 环境，onnxruntime（ddddocr 的核心依赖）
> 没有 musl wheel，装不进 HA 容器。sidecar 跑 glibc 镜像，与 HA 通过 HTTP 通信。
> OCR 实测识别率约 65%，集成端自动重试 6 次，累计成功率 ~97%。

## 实体

| 实体 | 说明 |
|---|---|
| 预付费余额 | 主实体（CNY），预付费户可用 |
| 共计欠费 | 属性含欠缴水费/违约金/垃圾处理费/未缴零头 |
| 上期账单月 | 最近一次抄表月份 |
| 上期用水量 | m³ |
| 上期水费 | 上期应缴水费（CNY） |
| 本期表底数 | 最近抄表止度（m³） |
| 账单明细 | state=账单条数，`bills` 属性为近一年全部明细（新→旧） |

`bills` 每条字段：`month / meter_date / prev_reading / reading / usage_m3 / price /
charge_cny / paid_cny / prev_odd / odd / penalty / pay_time / status`。

设备默认名「成都自来水」，图标为集成自带（`icon.png`，成都市自来水公司 logo）。

## 安装

### 第 1 步：部署 OCR sidecar（Docker 主机上）

```bash
mkdir -p /path/to/cdwater-ocr && cd /path/to/cdwater-ocr
# 放入本仓库 cdwater-ocr-sidecar/ 下的 4 个文件
sudo docker compose up -d --build
curl http://<主机IP>:18420/health    # 应返回 {"status": "ok"}
```

国内拉 `python:3.12-slim` 失败时，换源单独拉再 build：
`sudo docker pull docker.m.daocloud.io/library/python:3.12-slim`
（Dockerfile 的 `PYTHON_IMAGE` build-arg 可切换基础镜像源。）

### 第 2 步：安装集成

**HACS（推荐）**：HACS → 右上角菜单 → 自定义存储库 → 仓库填本仓库地址，类别选
`Integration` → 安装。

**手动**：把 `custom_components/cdwater/` 拷到 `/config/custom_components/cdwater/`。

重启 HA。

### 第 3 步：配置

设置 → 设备与服务 → 添加集成 → 「成都自来水」：

- **9 位用户号**：必填
- **OCR 服务地址**：`http://<sidecar主机IP>:18420/ocr`（按你的部署改）
- **刷新间隔**：默认 6 小时

或 YAML（会自动转成 UI 配置条目）：

```yaml
cdwater:
  ocr_url: http://192.168.50.100:18420/ocr
  accounts:
    - kh: "619xxxxxx"
      name: 水费        # 可选，设备备注名
      scan_interval: 6      # 刷新间隔（小时）
```

> ⚠️ 网站有 CloudWAF：刷新间隔 ≥ 1 小时（默认 6 小时足够，账单每月才更新一次），
> 高频查询会 418 被拦。

## 卡片示例

实际效果（深色主题，mushroom + apexcharts-card）：

![水费看板卡片](examples/screenshot.png)

完整卡片配置见 [`examples/water-card.yaml`](examples/water-card.yaml)：
上行 6 张 mushroom 数字卡（余额 / 欠费状态红绿 / 用水量 / 水费 / 表底数 / 账单月），
下行近 12 个账单月「用水量柱 + 水费线」合并图。

<details>
<summary>展开查看完整 YAML</summary>

```yaml
# 成都自来水费看板卡片（照燃气卡风格）
# 布局：上行 = 左侧 2×2 mushroom 数字卡 + 右侧 2 张信息卡（全部 zoom 0.6、等高紧凑）
#       下行 = 近 12 个账单月：用水量（柱）+ 水费（折线）
# 注意：line 系列的 extend_to: false 必须保留，删掉后 tooltip 会只显示用水量一行
type: vertical-stack
cards:
  - type: horizontal-stack
    cards:
      # 左侧：2 行 × 2 卡（horizontal-stack 保证与右侧卡片同高同尺寸）
      - type: vertical-stack
        cards:
          - type: horizontal-stack
            cards:
              - type: custom:mushroom-template-card
                entity: sensor.xxx_prepaid_balance
                primary: '{{ states(entity) }} 元'
                secondary: 预付费余额
                icon: mdi:wallet
                icon_color: blue
                tap_action:
                  action: more-info
              - type: custom:mushroom-template-card
                entity: sensor.xxx_arrears
                primary: '{{ states(entity) }} 元'
                secondary: "{{ '欠费' if states(entity) | float(0) > 0 else '已缴清' }}"
                icon: "{{ 'mdi:alert-circle' if states(entity) | float(0) > 0 else 'mdi:check-circle' }}"
                icon_color: "{{ 'red' if states(entity) | float(0) > 0 else 'green' }}"
                tap_action:
                  action: more-info
          - type: horizontal-stack
            cards:
              - type: custom:mushroom-template-card
                entity: sensor.xxx_bill_usage
                primary: '{{ states(entity) }} m³'
                secondary: 上期用水量
                icon: mdi:water
                icon_color: orange
                tap_action:
                  action: more-info
              - type: custom:mushroom-template-card
                entity: sensor.xxx_bill_charge
                primary: '{{ states(entity) }} 元'
                secondary: 上期水费
                icon: mdi:currency-cny
                icon_color: amber
                tap_action:
                  action: more-info
        card_mod:
          style: |
            :host {
              flex: 2 !important;
              zoom: 0.6;
            }
      # 右侧：2 张信息卡竖排
      - type: vertical-stack
        cards:
          - type: custom:mushroom-template-card
            entity: sensor.xxx_bill_reading
            primary: '{{ states(entity) }} m³'
            secondary: 本期表底数
            icon: mdi:counter
            icon_color: teal
            tap_action:
              action: more-info
          - type: custom:mushroom-template-card
            entity: sensor.xxx_bill_month
            primary: '{{ states(entity) }}'
            secondary: 上期账单月
            icon: mdi:calendar-month
            icon_color: blue
            tap_action:
              action: more-info
        card_mod:
          style: |
            :host {
              flex: 1 !important;
              zoom: 0.6;
            }
  # 月度趋势：柱状（用水量）+ 折线（水费）
  - type: custom:apexcharts-card
    header:
      title: 月度用水量与水费（近12个账单月）
      show: true
      show_states: true
    graph_span: 1year
    series:
      - entity: sensor.xxx_bill_history
        name: 用水量 m³
        type: column
        color: '#0a6cff'
        data_generator: |
          return (entity.attributes.bills || []).slice().reverse()
            .filter(e => e.usage_m3 != null)
            .map(e => [new Date(e.month + '-01').getTime(), e.usage_m3]);
      - entity: sensor.xxx_bill_history
        name: 水费 ¥
        type: line
        color: '#0c8a6e'
        stroke_width: 2
        extend_to: false
        data_generator: |
          return (entity.attributes.bills || []).slice().reverse()
            .filter(e => e.charge_cny != null)
            .map(e => [new Date(e.month + '-01').getTime(), e.charge_cny]);
    apex_config:
      chart:
        height: 220
      xaxis:
        type: datetime
        labels:
          style:
            fontSize: 11px
          datetimeFormatter:
            month: yy-MM
      legend:
        fontSize: 12px
      plotOptions:
        bar:
          columnWidth: 55%
      tooltip:
        shared: true
        x:
          format: yyyy-MM
    card_mod:
      style: |
        #header__title {
          font-size: 13px !important;
        }
```

> `sensor.xxx_*` 按你 HA 里的实际实体 ID 替换（实体详情页可查看）。

</details>

## 探测/调试工具

`dev/` 目录提供独立探测脚本 `cdwater_probe.py`（纯标准库 + 可选 ddddocr），
可在任意机器上验证接口与 OCR 精度，不用动 HA。

## 已知限制

- 账单明细只有"近一年"；更早历史靠 HA recorder 长期积累。
- 非预付费户余额可能恒为 0。
- 网站改版（验证码接口/字段顺序）会导致失效，用 dev/ 探测脚本重新核对。

## License

MIT
