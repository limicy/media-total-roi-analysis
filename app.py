import streamlit as st 
import pandas as pd 
import numpy as np 
from datetime import datetime 
import io 


# 设置页面配置 
st.set_page_config(page_title="视频号广告与内购 ROI 分析系统-累计月份", layout="wide") 


def clean_data(value): 
    """清洗数据，去除逗号和将'--'转换为0""" 
    if value == '--' or pd.isna(value): 
        return 0 
    if isinstance(value, str): 
        # 处理可能存在的括号、符号等
        cleaned = value.replace(',', '').strip()
        if cleaned == '' or cleaned == '--':
            return 0
        try:
            return float(cleaned)
        except ValueError:
            return 0
    return float(value) 


def process_data(df_source, df_consumption): 
    # 1. 数据清洗 
    for col in df_source.columns: 
        if '广告变现累计收入' in col or '内购付费累计收入' in col: 
            df_source[col] = df_source[col].apply(clean_data) 


    # 将消耗数据转换为字典方便查询，支持 '日期' 或 'date', '每日消耗' 或 '首登人数'(改为每日消耗) 等列名 
    consumption_cols = df_consumption.columns.tolist() 
    date_col = next((c for c in consumption_cols if '日期' in c or 'date' in c.lower()), consumption_cols[0]) 
    # 用户提到：1. 我上传的畅数注册文件内容中的列是“首登人数”更改为“每日消耗”
    # 我们优先找“每日消耗”，如果没有则找“首登人数”，如果都没有则取第二列
    cost_col = next((c for c in consumption_cols if '每日消耗' in c or '首登人数' in c or 'cost' in c.lower() or '注册' in c), 
                    consumption_cols[1] if len(consumption_cols) > 1 else consumption_cols[0]) 
    
    # 统一将该列重命名或在逻辑中使用其值
    df_consumption[cost_col] = df_consumption[cost_col].apply(clean_data)

    # 转换为统一的日期格式进行匹配 (关键修复：先 strip 再 to_datetime)
    def unify_date(df, col_name, label):
        try:
            # 确保列存在且处理可能存在的非字符串
            df[col_name] = df[col_name].astype(str).str.strip()
            # 强制转换为日期对象，再格式化为统一字符串
            df[col_name] = pd.to_datetime(df[col_name], errors='coerce').dt.strftime('%Y-%m-%d')
            # 检查是否有转换失败的日期
            if df[col_name].isna().any():
                st.warning(f"{label}中存在无法解析的日期，请检查格式。")
        except Exception as e:
            st.error(f"{label}'日期'处理错误: {e}")
            return False
        return True

    if not unify_date(df_source, '日期', '源数据'):
        return None, None, None, None, None, None

    if not unify_date(df_consumption, date_col, '消耗数据'):
        return None, None, None, None, None, None


    consumption_data_map = dict(zip(df_consumption[date_col], df_consumption[cost_col])) 


    # ------------------- 
    # Sheet1: 分成后内购+广告数据 
    # ------------------- 
    sheet1_data = [] 
    for _, row in df_source.iterrows(): 
        daily_data = {'日期': row['日期']} 
        for day in range(1, 91): 
            if day == 1: 
                ad_col = '首日 广告变现累计收入（分成后）' 
                inapp_col = '首日 内购付费累计收入（分成前）' 
            elif day == 2: 
                ad_col = '次日 广告变现累计收入（分成后）' 
                inapp_col = '次日 内购付费累计收入（分成前）' 
            else: 
                ad_col = f'{day}日 广告变现累计收入（分成后）' 
                inapp_col = f'{day}日 内购付费累计收入（分成前）' 


            if ad_col in df_source.columns and inapp_col in df_source.columns: 
                ad_income = row[ad_col] 
                inapp_income = row[inapp_col] * 0.6 
                daily_data[f'{day}日'] = ad_income + inapp_income 
            else: 
                daily_data[f'{day}日'] = 0 
        sheet1_data.append(daily_data) 
    sheet1_df = pd.DataFrame(sheet1_data) 


    # ------------------- 
    # Sheet2: 每天ROI及累计消耗 
    # ------------------- 
    sheet2_data = [] 
    cumulative_cost = 0 
    for index, row in df_source.iterrows(): 
        date = str(row['日期']) 
        daily_cost = consumption_data_map.get(date, 0) 
        cumulative_cost += daily_cost 
        daily_data = { 
            '累计消耗': cumulative_cost, 
            '日期': date, 
            '每日消耗': daily_cost 
        } 
        for day in range(1, 91): 
            col_name = f'{day}日' 
            if col_name in sheet1_df.columns: 
                income = sheet1_df.loc[index, col_name] 
                # ROI = 收入 / 每日消耗 (直接替代了 reg * price)
                roi = income / daily_cost if daily_cost != 0 else 0 
                daily_data[f'ROI{day}'] = roi 
            else: 
                daily_data[f'ROI{day}'] = 0 
        sheet2_data.append(daily_data) 
    sheet2_df = pd.DataFrame(sheet2_data) 


    # ------------------- 
    # Sheet3: 累计新增ROI (这里的“新增”指的是按消耗加权后的贡献) 
    # ------------------- 
    sheet3_data = [] 
    for index, row in sheet2_df.iterrows(): 
        date = row['日期'] 
        daily_cost = row['每日消耗'] 
        daily_data = {'日期': date, '每日消耗': daily_cost} 
        for day in range(1, 91): 
            roi_col = f'ROI{day}' 
            if roi_col in sheet2_df.columns: 
                col_data = sheet2_df[roi_col] 
                # 找到最后一个非零值的行索引 (动态分母定位) 
                if (col_data != 0).any(): 
                    last_idx = col_data.ne(0)[::-1].idxmax() 
                    # 分母 = 累计消耗累加到最后一个非0行 
                    cumulative_denominator = sheet2_df['累计消耗'].iloc[last_idx] 
                else: 
                    cumulative_denominator = 0 
                
                # 贡献 ROI = (当日消耗 / 累计消耗) * 当日 ROI 
                roi = (daily_cost / cumulative_denominator * row[roi_col]) if cumulative_denominator != 0 else 0 
                daily_data[f'ROI{day}'] = roi 
            else: 
                daily_data[f'ROI{day}'] = 0 
        sheet3_data.append(daily_data) 
    sheet3_df = pd.DataFrame(sheet3_data) 


    # ------------------- 
    # Sheet4: 汇总 
    # ------------------- 
    sheet4_data = [] 
    
    # 加权算法 
    weighted_row = {'计算类型': '加权算法'} 
    for day in range(1, 91): 
        roi_col = f'ROI{day}' 
        weighted_row[f'ROI{day}'] = sheet3_df[roi_col].sum() if roi_col in sheet3_df.columns else 0 
    sheet4_data.append(weighted_row) 


    # 累计回收算法 
    cumulative_row = {'计算类型': '累计回收算法'} 
    for day in range(1, 91): 
        if day == 1: 
            ad_col, inapp_col = '首日 广告变现累计收入（分成后）', '首日 内购付费累计收入（分成前）' 
        elif day == 2: 
            ad_col, inapp_col = '次日 广告变现累计收入（分成后）', '次日 内购付费累计收入（分成前）' 
        else: 
            ad_col, inapp_col = f'{day}日 广告变现累计收入（分成后）', f'{day}日 内购付费累计收入（分成前）' 


        if ad_col in df_source.columns and inapp_col in df_source.columns: 
            total_income = df_source[ad_col].sum() + df_source[inapp_col].sum() * 0.6 
            
            # 使用动态分母: 找到 ROI 列中最后一个非零值的行索引 
            roi_col = f'ROI{day}' 
            if roi_col in sheet2_df.columns and (sheet2_df[roi_col] != 0).any(): 
                last_idx = sheet2_df[roi_col].ne(0)[::-1].idxmax() 
                denominator = sheet2_df['累计消耗'].iloc[last_idx] 
            else: 
                denominator = 0 
                
            # 直接使用消耗作为分母
            cumulative_row[f'ROI{day}'] = total_income / denominator if denominator != 0 else 0 
        else: 
            cumulative_row[f'ROI{day}'] = 0 
    sheet4_data.append(cumulative_row) 


    # 均值测算 (仅对非零值进行平均) 
    mean_row = {'计算类型': '均值测算'} 
    for day in range(1, 91): 
        roi_col = f'ROI{day}' 
        if roi_col in sheet2_df.columns: 
            # 只计算非零值的均值 
            non_zero_data = sheet2_df[roi_col][sheet2_df[roi_col] != 0] 
            if not non_zero_data.empty: 
                mean_row[f'ROI{day}'] = non_zero_data.mean() 
            else: 
                mean_row[f'ROI{day}'] = 0 
        else: 
            mean_row[f'ROI{day}'] = 0 
    sheet4_data.append(mean_row) 


    # 广告 
    ad_row = {'计算类型': '广告'} 
    for day in range(1, 91): 
        ad_col = '首日 广告变现累计收入（分成后）' if day == 1 else ('次日 广告变现累计收入（分成后）' if day == 2 else f'{day}日 广告变现累计收入（分成后）') 
        if ad_col in df_source.columns: 
            total_ad_income = df_source[ad_col].sum() 
            
            # 使用动态分母 
            roi_col = f'ROI{day}' 
            if roi_col in sheet2_df.columns and (sheet2_df[roi_col] != 0).any(): 
                last_idx = sheet2_df[roi_col].ne(0)[::-1].idxmax() 
                denominator = sheet2_df['累计消耗'].iloc[last_idx] 
            else: 
                denominator = 0 
                
            ad_row[f'ROI{day}'] = total_ad_income / denominator if denominator != 0 else 0 
        else: 
            ad_row[f'ROI{day}'] = 0 
    sheet4_data.append(ad_row) 


    # 内购分成后 
    inapp_row = {'计算类型': '内购分成后'} 
    for day in range(1, 91): 
        inapp_col = '首日 内购付费累计收入（分成前）' if day == 1 else ('次日 内购付费累计收入（分成前）' if day == 2 else f'{day}日 内购付费累计收入（分成前）') 
        if inapp_col in df_source.columns: 
            total_inapp_income = df_source[inapp_col].sum() * 0.6 
            
            # 使用动态分母 
            roi_col = f'ROI{day}' 
            if roi_col in sheet2_df.columns and (sheet2_df[roi_col] != 0).any(): 
                last_idx = sheet2_df[roi_col].ne(0)[::-1].idxmax() 
                denominator = sheet2_df['累计消耗'].iloc[last_idx] 
            else: 
                denominator = 0 
                
            inapp_row[f'ROI{day}'] = total_inapp_income / denominator if denominator != 0 else 0 
        else: 
            inapp_row[f'ROI{day}'] = 0 
    sheet4_data.append(inapp_row) 


    sheet4_df = pd.DataFrame(sheet4_data) 
    
    # ------------------- 
    # Sheet: 算法说明 
    # ------------------- 
    algo_explanation = [ 
        { 
            '页签/项目': '分成后内购+广告数据', 
            '算法定义': '计算每日实际到账的预估总收入', 
            '计算公式': '广告收入(分成后) + 内购收入(分成前) * 60%', 
            '举例说明': '某日广告收入100元，内购收入200元，该日总收入 = 100 + 200 * 0.6 = 220元。' 
        }, 
        { 
            '页签/项目': '每天ROI及累计消耗', 
            '算法定义': '计算每一天新增用户在后续各天的独立ROI', 
            '计算公式': '当日回收金额 / 当日每日消耗', 
            '举例说明': '1月1日消耗350元。这批人在第3天共回收70元，则其ROI3 = 70 / 350 = 20%。' 
        }, 
        { 
            '页签/项目': '累计新增ROI', 
            '算法定义': '计算每一天的新增对整体大盘ROI的贡献度（动态分母法）', 
            '计算公式': '(当日消耗 / 动态累计消耗总数) * 当日ROI', 
            '举例说明': '假设1-7天总消耗3500元。1月1日消耗350元，其第7天ROI为50%，则它对大盘第7天ROI的贡献 = (350/3500) * 50% = 5%。' 
        }, 
        { 
            '页签/项目': '汇总：加权算法', 
            '算法定义': '对应 Sheet3 的每日贡献度求和，反映大盘真实回收进度', 
            '计算公式': '∑(当日贡献ROI)', 
            '举例说明': '将1月1日至1月31日所有日期对“ROI7”的贡献度加总，得到全月整体的第7天ROI。' 
        }, 
        { 
            '页签/项目': '汇总：累计回收算法', 
            '算法定义': '从全量收入与全量成本的角度计算整体回收', 
            '计算公式': '全量总回收 / 动态累计消耗总数', 
            '举例说明': '截止第7天，总共回收了5000元，总消耗3500元。累计ROI7 = 5000 / 3500 = 142.8%。' 
        }, 
        { 
            '页签/项目': '汇总：均值测算', 
            '算法定义': '剔除零值均值法，反映已产生数据的日期的平均表现', 
            '计算公式': 'Σ(非零ROI值) / 非零天数', 
            '举例说明': '有5天数据，ROI分别为 10%, 20%, 0, 0, 30%。均值 = (10%+20%+30%) / 3 = 20%（排除0值干扰）。' 
        }, 
        { 
            '页签/项目': '汇总：广告', 
            '算法定义': '仅计算广告变现部分的回收效率', 
            '计算公式': '全量广告收入(分成后) / 动态累计消耗总数', 
            '举例说明': '全月广告总收入3500元，总消耗3500元，则广告ROI = 3500 / 3500 = 100%。' 
        }, 
        { 
            '页签/项目': '汇总：内购分成后', 
            '算法定义': '仅计算内购付费（扣除平台分成后）部分的回收效率', 
            '计算公式': '(全量内购总额 * 60%) / 动态累计消耗总数', 
            '举例说明': '全月内购总额10000元，分成后6000元，总消耗3000元，则内购ROI = 6000 / 3000 = 200%。' 
        } 
    ] 
    algo_df = pd.DataFrame(algo_explanation) 
    
    return sheet1_df, sheet2_df, sheet3_df, sheet4_df, df_source, algo_df 


def main(): 
    st.title("📊 视频号广告与内购 ROI 分析系统-累计月份") 
    st.markdown(""" 
    本系统支持上传源数据和每日消耗数据，自动计算 ROI 并导出 Excel 报告。 
    """) 


    with st.sidebar: 
        st.header("配置参数") 
        st.info("注：当前逻辑直接使用'每日消耗'进行计算。")
        
    col1, col2 = st.columns(2) 
    with col1: 
        source_file = st.file_uploader("上传源数据 (CSV)", type=["csv"]) 
    with col2: 
        consumption_file = st.file_uploader("上传每日消耗数据 (CSV/Excel)", type=["csv", "xlsx"]) 


    if source_file and consumption_file: 
        try: 
            df_source_raw = pd.read_csv(source_file) 
            if consumption_file.name.endswith('.csv'): 
                df_consumption = pd.read_csv(consumption_file) 
            else: 
                df_consumption = pd.read_excel(consumption_file) 
            
            if st.button("开始分析并生成报表"): 
                with st.spinner("正在处理数据..."): 
                    s1, s2, s3, s4, s_raw, s_algo = process_data(df_source_raw.copy(), df_consumption) 
                    
                    if s1 is None: 
                        st.stop() 
                    
                    # 生成 Excel 内存流 
                    output = io.BytesIO() 
                    with pd.ExcelWriter(output, engine='xlsxwriter') as writer: 
                        s_algo.to_excel(writer, sheet_name='算法说明', index=False) 
                        s1.to_excel(writer, sheet_name='分成后内购+广告数据', index=False) 
                        s2.to_excel(writer, sheet_name='每天ROI及累计消耗', index=False) 
                        s3.to_excel(writer, sheet_name='累计消耗ROI', index=False) 
                        s4.to_excel(writer, sheet_name='汇总', index=False) 
                        s_raw.to_excel(writer, sheet_name='原始数据源', index=False) 
                        
                        # 简单的格式优化：设置算法说明页签的列宽 
                        workbook = writer.book 
                        worksheet = writer.sheets['算法说明'] 
                        worksheet.set_column('A:A', 25) 
                        worksheet.set_column('B:B', 45) 
                        worksheet.set_column('C:C', 50) 
                        worksheet.set_column('D:D', 60) 
                    
                    processed_data = output.getvalue() 
                    
                    st.success("分析完成！") 
                    st.download_button( 
                        label="📥 下载 ROI 分析报表 (Excel)", 
                        data=processed_data, 
                        file_name=f"ROI分析分析报表_{datetime.now().strftime('%Y%m%d_%H%M%S')}.xlsx", 
                        mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet" 
                    ) 
                    
                    # 预览汇总数据 
                    st.subheader("汇总数据预览") 
                    st.dataframe(s4) 
                    
        except Exception as e: 
            st.error(f"处理文件时出错: {e}") 
            st.info("请确保上传的文件格式正确，且包含必要的列（如'日期'、'广告变现累计收入'等）。") 


if __name__ == "__main__": 
    main() 
