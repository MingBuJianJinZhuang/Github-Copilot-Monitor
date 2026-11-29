from datetime import datetime
import logging

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

import database
from data_service import (
    DashboardDataUnavailable,
    fetch_backfill_data,
    load_dashboard_data,
    load_model_usage_history,
    load_total_usage_history,
)

logger = logging.getLogger(__name__)

def render_dashboard(current_user: str, current_token: str) -> None:
    st.markdown("""
    <style>
    .st-key-quota_overview [data-testid="stMetricValue"] {
        font-size: clamp(2rem, 7vw, 3rem);
        font-weight: 700;
        font-variant-numeric: tabular-nums;
    }
    .st-key-usage_actions button { min-height: 44px; }
    @media (max-width: 768px) {
        .stMainBlockContainer {
            padding: 3.25rem 1rem 1.25rem !important;
        }
        .stMainBlockContainer h1 {
            font-size: 1.6rem;
            line-height: 1.2;
            letter-spacing: -0.02em;
        }
        .st-key-usage_actions [data-testid="stHorizontalBlock"] {
            flex-wrap: nowrap;
            gap: 0.5rem;
        }
        .st-key-usage_actions [data-testid="stColumn"] {
            flex: 1 1 0 !important;
            min-width: 0;
        }
        [data-testid="stTabs"] [data-testid="stHorizontalBlock"] {
            flex-direction: column;
            gap: 1rem;
        }
        [data-testid="stTabs"] [data-testid="stColumn"] { width: 100%; }
    }
    </style>
    """, unsafe_allow_html=True)
    st.title("Copilot 用量概览")

    # 按钮先收集操作，再按页面顺序更新数据。
    with st.container(key="usage_actions"):
        col_refresh, col_backfill = st.columns(2)
        force_refresh = col_refresh.button("刷新数据", type="primary", width="stretch")
        do_backfill = col_backfill.button("回填本月", width="stretch")

    # ================= 回填历史数据（独立流程） =================
    # 通过 session_state 传递回填结果，回填完成后统一 rerun 一次，
    # 避免与下方“正在获取最新数据”的 spinner 交叉，也不再 sleep 硬等。
    backfill_result_key = "backfill_result"

    # 1) 展示上一次回填的结果，展示后立即清空，避免重复弹出
    if backfill_result_key in st.session_state:
        result = st.session_state.pop(backfill_result_key)
        if result["status"] == "success":
            st.toast(result["message"], icon="✅")
        elif result["status"] == "skipped":
            st.toast(result["message"], icon="⚠️")
        else:
            st.toast(result["message"], icon="❌")

    # 2) 用户点击回填，执行回填
    if do_backfill:
        now = datetime.now()
        days = list(range(1, now.day))
        if not days:
            st.session_state[backfill_result_key] = {
                "status": "skipped", "message": "本月还没有可回填的日期。",
            }
        else:
            with st.spinner("正在从月初重建账单用量…"):
                try:
                    backfill_data = fetch_backfill_data(
                        current_user, now.year, now.month, current_token, days,
                    )
                    if len(backfill_data) != len(days):
                        result = {
                            "status": "empty",
                            "message": "未取齐账单数据，本次未写入，请稍后重试。",
                        }
                    else:
                        count = database.backfill_history(backfill_data, current_user)
                        result = {
                            "status": "success",
                            "message": f"已补齐或修复 {count} 天的账单历史。",
                        }
                except Exception as error:
                    logger.warning("回填历史数据失败 (%s)", type(error).__name__)
                    result = {
                        "status": "empty",
                        "message": "回填失败，请确认数据库已迁移后重试。",
                    }
                st.session_state[backfill_result_key] = result
        # 回填结束，统一 rerun：让结果提示与刷新后的图表在同一次干净渲染中出现
        st.rerun()

    # ================= 数据获取 =================
    # 获取数据；手动刷新时明确绕过 15 分钟缓存。
    with st.spinner("正在获取最新数据..."):
        try:
            data = load_dashboard_data(current_user, current_token, force_refresh)
        except DashboardDataUnavailable:
            st.error("无法读取账单或历史数据，请稍后重试。")
            st.stop()

    quota_info, models = data.quota_info, data.models
    if data.collected_at and st.session_state.get("saved_usage_at") != data.collected_at:
        try:
            database.save_daily_usage(
                current_user, data.collected_at, quota_info,
                data.total_gross, data.current_models_usage,
            )
            st.session_state["saved_usage_at"] = data.collected_at
        except Exception as error:
            logger.warning("保存账单失败 (%s)", type(error).__name__)
            st.toast("数据库保存失败，请确认已执行迁移。", icon="⚠️")

    # ================= 顶部状态与指标提示 =================
    if data.data_source == "offline":
        st.warning(f"GitHub 账单暂不可用，显示历史数据（{data.update_time_str}）。")
    elif data.data_source == "cache":
        st.caption(f"缓存 · 采集于 {data.update_time_str}")
    else:
        st.caption(f"账单采集于 {data.update_time_str}")

    if quota_info is None:
        st.warning("配额暂不可用，可继续查看账单用量。")
    else:
        with st.container(border=True, key="quota_overview"):
            included = quota_info["included_credits"]
            used = quota_info["used_credits"]
            remaining = quota_info["remaining_credits"]
            st.metric("剩余额度", f"{remaining:,.2f}".rstrip("0").rstrip("."))
            progress = min(1.0, max(0.0, used / included)) if included else 0.0
            st.progress(progress, text=f"已用 {used:,.2f} / {included:,.2f} Credits")
            st.markdown(
                f"**重置** · {quota_info['reset_time_text']} · "
                f"剩余 {quota_info['remaining_time_text']}"
            )
            plan = quota_info["plan"].upper()
            account_type = quota_info.get("account_status", "未知账户类型")
            st.caption(f"{plan} · {account_type}")
            if quota_info.get("snapshot_date"):
                st.caption(f"历史配额日期 · {quota_info['snapshot_date']}")

    # ================= 图表与明细展示 =================
    # st.subheader("📈 额度消耗趋势")
    now = datetime.now()

    # 预处理表格和饼图的数据（提取到 tabs 外面，避免重复计算）
    if not models:
        logger.info("当前月份暂无消耗记录，跳过图表和表格渲染。")
    else:
        table_data = []
        for model_name, stats in models.items():
            table_data.append({
                "模型名称": model_name,
                "消耗数量 (Gross)": round(stats["gross_quantity"], 2),
                "消耗占比": f"{stats['percentage']:.2f}%",
                "产生费用 ($)": (round(stats["gross_amount"], 4)
                                if stats["gross_amount"] is not None else "—")
            })
        table_data = sorted(table_data, key=lambda x: x["消耗数量 (Gross)"], reverse=True)
        df = pd.DataFrame(table_data)

        pie_chart_data = pd.DataFrame({
            "模型名称": [
                item["模型名称"]
                if len(item["模型名称"]) <= 32
                else f"{item['模型名称'][:29]}..."
                for item in table_data
            ],
            "完整模型名称": [item["模型名称"] for item in table_data],
            "消耗占比": [float(item["消耗占比"].strip('%')) for item in table_data]
        })

    # 使用 Tabs 折叠杂乱的图表 (新增：让界面更干净)
    tab1, tab2, tab3 = st.tabs(["趋势", "模型明细", "模型占比"])

    # --- Tab 1: 趋势图 ---
    with tab1:
        try:
            total_usage_history = load_total_usage_history(now.year, now.month, current_user)
            known_dates = {day for day, _ in total_usage_history}
            model_usage_history = [
                row for row in load_model_usage_history(now.year, now.month, current_user)
                if row[0] in known_dates
            ]
        except Exception as error:
            logger.warning("读取趋势失败 (%s)", type(error).__name__)
            st.warning("暂时无法读取历史趋势。")
            total_usage_history, model_usage_history = [], []
        if not models:
            st.info("当前月份暂无消耗记录。")
        col_total, col_model = st.columns(2)
        
        with col_total:
            st.markdown("**整体消耗趋势**")
            if total_usage_history:
                df_total = pd.DataFrame(total_usage_history, columns=["日期", "账单用量 (Gross Credits)"])
                df_total["日期"] = pd.to_datetime(df_total["日期"])
                
                start = df_total["日期"].min()
                end = df_total["日期"].max()
                step = max(2, ((end - start).days + 5) // 6)
                tickvals = pd.date_range(start=start, end=end, freq=f"{step}D").tolist()

                # ================= 修改这里：改回折线图 =================
                fig_total = go.Figure()
                fig_total.add_trace(go.Scatter(
                    x=df_total["日期"], y=df_total["账单用量 (Gross Credits)"],
                    mode='lines+markers',
                    # 去掉了 shape='spline'，变为直线
                    line=dict(color='#17624F', width=3),
                    # 去掉了 fill='tozeroy' 和 fillcolor，不再填充面积
                    marker=dict(size=6)
                ))
                # ========================================================
                
                fig_total.update_layout(
                    margin=dict(l=10, r=12, t=10, b=32),
                    height=320,
                    xaxis=dict(
                        type="date",
                        tickformat="%m-%d",
                        tickvals=tickvals,
                        tickangle=0,
                        showgrid=False,
                        tickfont=dict(size=11)
                    ),
                    yaxis=dict(showgrid=True, gridcolor='#f0f2f6'),
                    plot_bgcolor='rgba(0,0,0,0)', paper_bgcolor='rgba(0,0,0,0)'
                )
                st.plotly_chart(fig_total, width="stretch")
            else:
                logger.info("当前月份暂无整体消耗历史数据，跳过整体趋势图渲染。")

        with col_model:
            st.markdown("**各模型消耗趋势**")
            if model_usage_history:
                df_model = pd.DataFrame(model_usage_history, columns=["日期", "模型名称", "已用额度(Model)"])
                df_model_pivot = df_model.pivot(index="日期", columns="模型名称", values="已用额度(Model)").fillna(0).sort_index()
                st.line_chart(df_model_pivot, width="stretch")
            else:
                logger.info("当前月份暂无模型消耗历史数据，跳过模型趋势图渲染。")

    # --- Tab 2: 表格与柱状图 ---
    with tab2:
        if not models:
            st.info("当前月份暂无消耗记录。")
        else:
            # 绘制横向柱状图
            st.markdown("**各模型消耗数量 (Gross)**")
            df_chart = df.sort_values(by="消耗数量 (Gross)", ascending=True)
            fig_bar = px.bar(
                df_chart, x="消耗数量 (Gross)", y="模型名称", orientation='h',
                text="消耗数量 (Gross)", color="模型名称",
                color_discrete_sequence=px.colors.qualitative.Pastel
            )
            fig_bar.update_layout(
                showlegend=False, margin=dict(l=0, r=0, t=10, b=0), height=280,
                xaxis=dict(showgrid=True, gridcolor='#f0f2f6'), yaxis=dict(title="")
            )
            fig_bar.update_traces(texttemplate='%{text:.2f}', textposition='outside')
            st.plotly_chart(fig_bar, width="stretch")

            html_table = df.to_html(index=False, classes="custom-table", border=0)
            html_table = html_table.replace(
                "<tr>",
                '<tr tabindex="0">',
            )

            # 使用 CSS focus 状态实现点击高亮，不触发 Streamlit 重运行。
            st.markdown(
                """
                <style>
                .custom-table {
                    width: 100%;
                    table-layout: fixed;
                    border-collapse: collapse;
                    margin-top: 10px;
                }
                .custom-table th,
                .custom-table td {
                    padding: 10px;
                    text-align: center !important;
                    border-bottom: 1px solid #ddd;
                }
                .custom-table th {
                    background-color: #f8f9fa;
                    color: #333;
                    font-weight: bold;
                    border-bottom: 2px solid #ddd;
                    border-top: 1px solid #ddd;
                }
                .custom-table th:first-child,
                .custom-table td:first-child {
                    width: 40%;
                    max-width: 40%;
                    overflow: hidden;
                    text-overflow: ellipsis;
                    white-space: nowrap;
                }
                @media (max-width: 768px) {
                    .custom-table th, .custom-table td {
                        padding: 7px 4px;
                        font-size: 0.82rem;
                        overflow-wrap: anywhere;
                    }
                }
                .custom-table tbody tr {
                    cursor: pointer;
                    outline: none;
                }
                .custom-table tbody tr:hover,
                .custom-table tbody tr:focus {
                    background-color: #D6EAF8 !important;
                }
                </style>
                """,
                unsafe_allow_html=True,
            )
            st.markdown(html_table, unsafe_allow_html=True)

    # --- Tab 3: 环形图 ---
    with tab3:
        if not models:
            st.info("当前月份暂无消耗记录。")
        else:
            st.markdown("**各模型消耗占比**")
            fig_pie = px.pie(
                pie_chart_data, values='消耗占比', names='模型名称', hole=0.6,
                color_discrete_sequence=px.colors.qualitative.Pastel
            )
            fig_pie.update_traces(
                customdata=pie_chart_data[["完整模型名称"]],
                hovertemplate="%{customdata[0]}<br>消耗占比：%{value:.2f}%<extra></extra>",
                textinfo='percent',
                textposition='inside',
                hoverinfo='label+value',
            )
            fig_pie.update_layout(
                margin=dict(t=20, b=120, l=20, r=20),
                height=500,
                showlegend=True,
                legend=dict(
                    orientation="h",
                    yanchor="top",
                    y=-0.18,
                    xanchor="center",
                    x=0.5,
                ),
            )
            st.plotly_chart(fig_pie, width="stretch")
