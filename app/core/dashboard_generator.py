import os
import re
import json
import pandas as pd
from datetime import datetime
import xlsxwriter

from core.language_config import language_config

class DashboardGenerator:
    def __init__(self, log_filepath: str, hub_dir: str, default_target: str):
        self.log_filepath = log_filepath
        self.hub_dir = hub_dir
        self.default_target = default_target

    @staticmethod
    def _read_content_sample(filepath: str) -> str:
        """Read enough translated content to identify its Canvas object type."""
        try:
            with open(filepath, 'r', encoding='utf-8', errors='ignore') as content_file:
                return content_file.read(131072).lower()
        except (OSError, TypeError):
            return ""

    @classmethod
    def _infer_content_type(cls, filepath: str) -> str:
        """Infer the user-facing Canvas content type from an IMSCC file."""
        normalized_path = str(filepath or "").replace('\\', '/').lower()
        basename = os.path.basename(normalized_path)
        extension = os.path.splitext(basename)[1]
        if extension == '.docx':
            return 'Word Document'
        if extension == '.xlsx':
            return 'Excel Workbook'
        content_sample = cls._read_content_sample(filepath)

        if '/wiki_content/' in normalized_path:
            return 'Page'
        if 'question_bank' in normalized_path or '<objectbank' in content_sample or '<assessment_question_bank' in content_sample:
            return 'Question Bank'
        if (
            'quiz' in normalized_path
            or '/non_cc_assessments/' in normalized_path
            or basename == 'assessment_meta.xml'
            or '<assessment ' in content_sample
            or '<assessment>' in content_sample
        ):
            return 'Quiz'
        if basename == 'assignment_settings.xml' or '<assignment ' in content_sample or '<assignment>' in content_sample:
            return 'Assignment'
        if 'discussion' in normalized_path or '<discussion_topic' in content_sample:
            return 'Discussion'
        if 'announcement' in normalized_path:
            return 'Announcement'
        if 'rubric' in normalized_path or '<rubric ' in content_sample or '<rubric>' in content_sample:
            return 'Rubric'
        if 'module_meta' in basename or '<module ' in content_sample:
            return 'Module'
        if '/course_settings/' in normalized_path:
            return 'Course Settings'
        if basename == 'imsmanifest.xml':
            return 'Course Manifest'
        if extension in ('.html', '.htm'):
            return 'Page'
        if extension == '.qti':
            return 'Quiz'
        if extension == '.txt':
            return 'Text Content'
        return 'Other'

    @staticmethod
    def _link_actions_page_name(page_title: str, filepath: str) -> str:
        """Match the display-name convention used by the Link Actions sheet."""
        title = str(page_title or '').strip()
        filename = os.path.basename(str(filepath or ''))
        if not title:
            return filename
        if not filename or title == filename or title.endswith(f'({filename})'):
            return title
        return f'{title} ({filename})'

    def generate(
        self,
        _log_func,
        report_name=None,
        report_code=None,
        review_pages=None,
        excluded_sheets=None,
        translation_id_registry=None,
    ):
        msg = "Generating Excel Analytics Dashboard..."
        print(f"\n[DashboardGenerator] {msg}")
        _log_func(msg)
        
        data = []
        if os.path.exists(self.log_filepath):
            session_target = self.default_target
            with open(self.log_filepath, 'r', encoding='utf-8') as f:
                for line in f:
                    line = line.strip()
                    if not line: continue
                    
                    session_match = re.match(r'--- New Session \(Target: (.*?)\) ---', line)
                    if session_match:
                        session_target = session_match.group(1)
                        continue
                        
                    log_match = re.match(r'\[(.*?)\] (.*)', line)
                    if log_match:
                        ts_str, message = log_match.group(1), log_match.group(2)
                        try:
                            timestamp = datetime.strptime(ts_str, '%Y-%m-%d %H:%M:%S')
                        except:
                            timestamp = None
                        
                        bot_name = 'System'
                        bot_match = re.match(r'^\[(.*?)\]\s*(.*)', message)
                        if bot_match:
                            bot_name = bot_match.group(1)
                            message = bot_match.group(2)

                        entry = {
                            'Timestamp': timestamp,
                            'Date': timestamp.date() if timestamp else None,
                            'Hour': timestamp.hour if timestamp else None,
                            'Target Language': session_target,
                            'Event Type': 'Log',
                            'Bot': bot_name,
                            'File Path': '',
                            'File Name': '',
                            'Status': 'Info',
                            'Message': message
                        }
                        
                        if message.startswith('Delegating '):
                            m = re.match(r'Delegating (.*) to (.*)', message)
                            if m:
                                entry['Event Type'] = 'Delegation'
                                entry['Status'] = 'Success'
                                entry['File Path'] = m.group(1)
                                entry['Bot'] = m.group(2)
                                entry['File Name'] = entry['File Path'].split('/')[-1]
                        elif message.startswith('Skipping ignored'):
                            entry['Event Type'] = 'Skipped'
                            entry['Status'] = 'Warning'
                            entry['File Path'] = message.replace('Skipping ignored system file: ', '')
                            entry['File Name'] = os.path.basename(entry['File Path'])
                        elif message.startswith('Skipping already translated'):
                            entry['Event Type'] = 'Skipped (Already Translated)'
                            entry['Status'] = 'Info'
                            entry['File Path'] = message.replace('Skipping already translated file: ', '')
                            entry['File Name'] = os.path.basename(entry['File Path'])
                        elif 'Skipping AuditorBot' in message:
                            entry['Event Type'] = 'Skipped (Size Limit)'
                            entry['Status'] = 'Warning'
                        elif message.startswith('CourseInfo: '):
                            entry['Event Type'] = 'Course Info'
                            entry['Message'] = message.replace('CourseInfo: ', '')
                            entry['Status'] = 'Info'
                        elif message.startswith('ExtLink: '):
                            entry['Event Type'] = 'External Link'
                            entry['Bot'] = 'LinkBot'
                            parts = message.replace('ExtLink: ', '').split(',', 2)
                            if len(parts) == 3:
                                entry['File Name'] = parts[0]
                                entry['Message'] = f"{parts[1]} | {parts[2]}"
                            entry['Status'] = 'Info'
                        elif message.startswith('GoogleLinkStripped: '):
                            entry['Event Type'] = 'Google Link Stripped'
                            entry['Bot'] = 'LinkBot'
                            parts = message.replace('GoogleLinkStripped: ', '').split(',', 2)
                            if len(parts) == 3:
                                entry['File Name'] = parts[0]
                                entry['Message'] = f"{parts[1]} | {parts[2]}"
                            entry['Status'] = 'Success'
                        elif message.startswith('MappedLink: '):
                            entry['Event Type'] = 'Mapped Link'
                            entry['Bot'] = 'LinkBot'
                            parts = message.replace('MappedLink: ', '').split(',', 2)
                            if len(parts) == 3:
                                entry['File Name'] = parts[0]
                                entry['Message'] = f"{parts[1]} | {parts[2]}"
                            entry['Status'] = 'Success'
                        elif message.startswith('CommentedLink: ') or message.startswith('SkippedLinkWithComment: '):
                            entry['Event Type'] = 'Commented Link'
                            entry['Bot'] = 'LinkBot'
                            if message.startswith('CommentedLink: '):
                                raw_data = message.replace('CommentedLink: ', '')
                                entry['Status'] = 'Success'
                            else:
                                raw_data = message.replace('SkippedLinkWithComment: ', '')
                                entry['Status'] = 'Info'
                            parts = raw_data.split(',', 2)
                            if len(parts) == 3:
                                entry['File Name'] = parts[0]
                                entry['Message'] = f"{parts[1]} | {parts[2]}"
                        elif message.startswith('ObsoleteLink: '):
                            entry['Event Type'] = 'Obsolete Link'
                            entry['Bot'] = 'LinkBot'
                            parts = message.replace('ObsoleteLink: ', '').split(',', 2)
                            if len(parts) == 3:
                                entry['File Name'] = parts[0]
                                entry['Message'] = f"{parts[1]} | {parts[2]}"
                            entry['Status'] = 'Warning'
                        elif message.startswith('SkippedLink: '):
                            entry['Event Type'] = 'Skipped Link'
                            entry['Bot'] = 'LinkBot'
                            parts = message.replace('SkippedLink: ', '').split(',', 1)
                            if len(parts) == 2:
                                entry['File Name'] = parts[0]
                                entry['Message'] = parts[1]
                            entry['Status'] = 'Info'
                        elif message.startswith('FileTypeCount: '):
                            entry['Event Type'] = 'File Type Count'
                            parts = message.replace('FileTypeCount: ', '').split('|', 1)
                            if len(parts) == 2:
                                entry['File Name'] = parts[0]
                                entry['Message'] = parts[1]
                            entry['Status'] = 'Info'
                        elif message.startswith('TranslatedPage: '):
                            entry['Event Type'] = 'Translated Page'
                            entry['Status'] = 'Success'
                            parts = message.replace('TranslatedPage: ', '').split(' | ', 1)
                            if len(parts) == 2:
                                entry['Message'] = parts[0]
                                entry['File Path'] = parts[1]
                                entry['File Name'] = os.path.basename(parts[1])
                            else:
                                entry['Message'] = message.replace('TranslatedPage: ', '')
                        elif message.startswith('OfficeDocumentOutcome: '):
                            entry['Event Type'] = 'Office Document Outcome'
                            try:
                                outcome = json.loads(
                                    message.replace('OfficeDocumentOutcome: ', '', 1)
                                )
                                entry['Status'] = str(outcome.get('status', 'Info'))
                                entry['File Path'] = str(outcome.get('filepath', ''))
                                entry['File Name'] = os.path.basename(entry['File Path'])
                                entry['Bot'] = (
                                    str(outcome.get('document_type', 'Office'))
                                    + 'TranslationBot'
                                )
                                entry['Document Type'] = str(
                                    outcome.get('document_type', '')
                                )
                                entry['Translated Nodes'] = int(
                                    outcome.get('translated_nodes', 0) or 0
                                )
                                entry['Translated XML Parts'] = int(
                                    outcome.get('translated_parts', 0) or 0
                                )
                                entry['Message'] = str(outcome.get('detail', ''))
                            except (json.JSONDecodeError, TypeError, ValueError):
                                entry['Status'] = 'Error'
                                entry['Message'] = 'Malformed Office document outcome log.'
                        elif 'error' in message.lower() or 'exception' in message.lower():
                            entry['Status'] = 'Error'
                            entry['Event Type'] = 'Error'
                        elif message.startswith('MissingAltText: '):
                            entry['Event Type'] = 'Missing Alt Text'
                            entry['Bot'] = 'ImageBot'
                            parts = message.replace('MissingAltText: ', '').split(',', 2)
                            if len(parts) >= 2:
                                entry['File Name'] = parts[0]
                                entry['Message'] = parts[1]
                                entry['Generated EN Alt Text'] = parts[2] if len(parts) == 3 else ""
                            entry['Status'] = 'Warning'
                        elif 'Found references' in message or 'Found ' in message:
                            entry['Status'] = 'Success'
                            entry['Event Type'] = 'Extraction Found'
                            
                        data.append(entry)

        if not data:
            _log_func("[DashboardGenerator] No data to generate dashboard.")
            return
            
        df = pd.DataFrame(data)
        
        course_name = report_name or "Course"
        course_code = report_code or "UNKNOWN"
        if report_name is None or report_code is None:
            course_info_rows = df[df['Event Type'] == 'Course Info']
            if not course_info_rows.empty:
                msg = course_info_rows.iloc[-1]['Message']
                parts = msg.split('|')
                if len(parts) >= 2:
                    if report_name is None:
                        course_name = parts[0].strip()
                    if report_code is None:
                        course_code = parts[1].strip()
                
        safe_course_name = "".join([c for c in course_name if c.isalpha() or c.isdigit() or c==' ']).rstrip()
        if not safe_course_name:
            safe_course_name = "Course"
            
        excel_filename = f"{safe_course_name} Translation Report.xlsx"
        reports_dir = os.path.join(self.hub_dir, "Reports")
        os.makedirs(reports_dir, exist_ok=True)
        excel_path = os.path.join(reports_dir, excel_filename)
        workbook = xlsxwriter.Workbook(excel_path)

        # Custom Formats
        title_fmt = workbook.add_format({'bold': True, 'font_size': 26, 'font_color': '#2C3E50', 'bg_color': '#ECF0F1', 'align': 'center', 'valign': 'vcenter'})
        subtitle_fmt = workbook.add_format({'bold': True, 'font_size': 14, 'font_color': '#7F8C8D', 'bg_color': '#ECF0F1', 'align': 'center'})
        header_fmt = workbook.add_format({'bold': True, 'font_color': 'white', 'bg_color': '#34495E', 'border': 1, 'align': 'center'})
        cell_fmt = workbook.add_format({'border': 1, 'valign': 'vcenter'})
        date_fmt = workbook.add_format({'num_format': 'yyyy-mm-dd hh:mm:ss', 'border': 1, 'valign': 'vcenter'})
        kpi_header_fmt = workbook.add_format({'bold': True, 'font_size': 12, 'font_color': 'white', 'bg_color': '#2980B9', 'align': 'center', 'border': 1})
        kpi_val_fmt = workbook.add_format({'bold': True, 'font_size': 20, 'font_color': '#2C3E50', 'align': 'center', 'border': 1, 'bg_color': '#D6EAF8'})
        success_fmt = workbook.add_format({'bg_color': '#C8E6C9', 'font_color': '#1B5E20'})
        warning_fmt = workbook.add_format({'bg_color': '#FFE082', 'font_color': '#E65100'})
        error_fmt = workbook.add_format({'bg_color': '#FFCDD2', 'font_color': '#B71C1C'})
        translated_review_fmt = workbook.add_format({'border': 1, 'valign': 'vcenter', 'bg_color': '#D9D9D9'})
        student_review_fmt = workbook.add_format({'border': 1, 'valign': 'vcenter', 'bg_color': '#FFF2CC'})
        professional_review_fmt = workbook.add_format({'border': 1, 'valign': 'vcenter', 'bg_color': '#C6E0B4'})

        # SHEET 1: Dashboard
        dash = workbook.add_worksheet('Dashboard')
        dash.hide_gridlines(2)
        dash.set_column('A:A', 2)
        dash.set_column('B:G', 20)
        dash.set_row(1, 40)
        dash.merge_range('B2:G2', 'Course Translation Hub Analytics', title_fmt)
        dash.merge_range('B3:G3', 'Automated Bot Performance & Log Analysis', subtitle_fmt)
        
        dash.merge_range('B4:G4', f'Course: {course_name} ({course_code})', workbook.add_format({'bold': True, 'font_size': 14, 'align': 'center'}))
        
        dash.write('B5', 'Total Log Events', kpi_header_fmt)
        dash.write_formula('B6', '=COUNTA(\'Raw Logs\'!A:A)-1', kpi_val_fmt)
        dash.write('D5', 'Successful Operations', kpi_header_fmt)
        dash.write_formula('D6', '=COUNTIF(\'Raw Logs\'!I:I, "Success")', kpi_val_fmt)
        dash.write('F5', 'Errors / Warnings', kpi_header_fmt)
        dash.write_formula('F6', '=COUNTIF(\'Raw Logs\'!I:I, "Error") + COUNTIF(\'Raw Logs\'!I:I, "Warning")', kpi_val_fmt)
        
        dash.write('B8', 'Filter Bot Activity:', workbook.add_format({'bold': True, 'font_size': 12}))
        bots_list = list(df['Bot'].dropna().unique())
        if bots_list:
            dash.data_validation('C8', {'validate': 'list', 'source': bots_list})
            dash.write('C8', bots_list[0], workbook.add_format({'border': 1, 'bg_color': '#FFFFE0'}))
        dash.write('B9', 'Events for Selected Bot:', workbook.add_format({'bold': True}))
        dash.write_formula('C9', '=COUNTIF(\'Raw Logs\'!F:F, C8)', workbook.add_format({'bold': True, 'font_size': 14, 'color': '#2980B9'}))

        dash.write('I5', 'Skipped Files', header_fmt)
        dash.set_column('I:I', 40)
        skipped_df = df[df['Event Type'].str.contains('Skipped', na=False)]
        row_idx = 5
        for idx, row in skipped_df.iterrows():
            dash.write(row_idx, 8, str(row['File Name']), cell_fmt)
            row_idx += 1
            
        dash.write('K5', 'File Extension', header_fmt)
        dash.write('L5', 'Total Count', header_fmt)
        dash.set_column('K:L', 15)
        
        file_counts_rows = df[df['Event Type'] == 'File Type Count']
        row_idx = 5
        for idx, row in file_counts_rows.iterrows():
            dash.write(row_idx, 10, str(row['File Name']), cell_fmt)
            dash.write(row_idx, 11, int(row['Message']), cell_fmt)
            row_idx += 1

        # SHEET 2: Bot Statistics
        bot_stats = workbook.add_worksheet('Bot Analysis')
        bot_stats.set_column('A:E', 20)
        bot_stats.write_row('A1', ['Bot Name', 'Total Events', 'Successes', 'Warnings', 'Errors'], header_fmt)
        
        row_idx = 1
        for bot in bots_list:
            bot_stats.write(row_idx, 0, bot, cell_fmt)
            bot_stats.write_formula(row_idx, 1, f'=COUNTIFS(\'Raw Logs\'!F:F, "{bot}")', cell_fmt)
            bot_stats.write_formula(row_idx, 2, f'=COUNTIFS(\'Raw Logs\'!F:F, "{bot}", \'Raw Logs\'!I:I, "Success")', cell_fmt)
            bot_stats.write_formula(row_idx, 3, f'=COUNTIFS(\'Raw Logs\'!F:F, "{bot}", \'Raw Logs\'!I:I, "Warning")', cell_fmt)
            bot_stats.write_formula(row_idx, 4, f'=COUNTIFS(\'Raw Logs\'!F:F, "{bot}", \'Raw Logs\'!I:I, "Error")', cell_fmt)
            row_idx += 1
            
        bot_chart = workbook.add_chart({'type': 'column', 'subtype': 'stacked'})
        bot_chart.add_series({
            'name': 'Successes',
            'categories': ['Bot Analysis', 1, 0, row_idx-1, 0],
            'values': ['Bot Analysis', 1, 2, row_idx-1, 2],
            'fill': {'color': '#4CAF50'}
        })
        bot_chart.add_series({
            'name': 'Warnings',
            'categories': ['Bot Analysis', 1, 0, row_idx-1, 0],
            'values': ['Bot Analysis', 1, 3, row_idx-1, 3],
            'fill': {'color': '#FFC107'}
        })
        bot_chart.add_series({
            'name': 'Errors',
            'categories': ['Bot Analysis', 1, 0, row_idx-1, 0],
            'values': ['Bot Analysis', 1, 4, row_idx-1, 4],
            'fill': {'color': '#F44336'}
        })
        bot_chart.set_title({'name': 'Bot Reliability Breakdown'})
        bot_stats.insert_chart('A10', bot_chart, {'x_scale': 1.5, 'y_scale': 1.5})

        # SHEET 3: Raw Logs
        logs_sheet = workbook.add_worksheet('Raw Logs')
        logs_sheet.set_tab_color('#95A5A6')
        
        columns = list(df.columns)
        logs_sheet.write_row('A1', columns, header_fmt)
        
        for r_num, row_data in df.iterrows():
            for c_num, val in enumerate(row_data):
                if pd.isna(val):
                    val = ''
                if columns[c_num] == 'Timestamp' and val != '':
                    logs_sheet.write_datetime(r_num+1, c_num, val, date_fmt)
                else:
                    logs_sheet.write(r_num+1, c_num, val, cell_fmt)
                    
        logs_sheet.set_column('A:A', 20)
        logs_sheet.set_column('B:D', 12)
        logs_sheet.set_column('E:F', 20)
        logs_sheet.set_column('G:H', 30)
        logs_sheet.set_column('I:I', 15)
        logs_sheet.set_column('J:J', 80)
        logs_sheet.autofilter(0, 0, len(df), len(columns)-1)
        
        logs_sheet.conditional_format(1, 8, len(df), 8, {'type': 'cell', 'criteria': '==', 'value': '"Success"', 'format': success_fmt})
        logs_sheet.conditional_format(1, 8, len(df), 8, {'type': 'cell', 'criteria': '==', 'value': '"Warning"', 'format': warning_fmt})
        logs_sheet.conditional_format(1, 8, len(df), 8, {'type': 'cell', 'criteria': '==', 'value': '"Error"', 'format': error_fmt})

        # SHEET 4: Translated Pages
        if review_pages is None:
            translated_pages_df = df[df['Event Type'] == 'Translated Page'].copy()
            translated_pages_df['Review Status'] = 'Translated'
            translated_pages_df['Details'] = ''
        else:
            translated_pages_df = pd.DataFrame([
                {
                    'Message': page.get('title', ''),
                    'File Path': page.get('filepath', ''),
                    'Review Status': page.get('status', 'Translated'),
                    'Details': page.get('details', ''),
                }
                for page in review_pages
            ])
        
        if not translated_pages_df.empty:
            translated_pages_df = translated_pages_df.drop_duplicates(subset=['Message', 'File Path'])
            
            title_counts = translated_pages_df['Message'].value_counts()
            translated_pages_df['Duplicate Flag'] = translated_pages_df['Message'].apply(
                lambda x: 'Duplicate Name (FIX EN Course)' if title_counts.get(x, 0) > 1 else ''
            )
            
            pages_sheet = workbook.add_worksheet('Translated Pages')
            pages_sheet.set_column('A:A', 60)
            pages_sheet.set_column('B:B', 20)
            
            pages_sheet.write('A1', 'Page Name', header_fmt)
            pages_sheet.write('B1', 'Flag', header_fmt)
            
            r_idx = 1
            for idx, row in translated_pages_df.iterrows():
                pages_sheet.write(r_idx, 0, str(row['Message']), cell_fmt)
                flag = str(row['Duplicate Flag'])
                if flag:
                    pages_sheet.write(r_idx, 1, flag, warning_fmt)
                else:
                    pages_sheet.write(r_idx, 1, '', cell_fmt)
                r_idx += 1

        # SHEET 5: Translation Review
        review_sheet = workbook.add_worksheet('Translation Review')
        review_sheet.set_column('A:A', 70)
        review_sheet.set_column('B:B', 22)
        review_sheet.set_column('C:D', 45)
        review_sheet.set_column('E:E', 26)
        review_sheet.set_column('F:F', 80)
        review_sheet.freeze_panes(1, 0)
        review_sheet.write_row(
            'A1',
            [
                'Page Name',
                'Type',
                'Link EN',
                f"Link {language_config(self.default_target)['report_suffix']}",
                'Status',
                'Details',
            ],
            header_fmt,
        )

        review_rows = []
        if not translated_pages_df.empty:
            for _, row in translated_pages_df.iterrows():
                filepath = str(row.get('File Path', '') or '')
                review_rows.append((
                    self._link_actions_page_name(row.get('Message', ''), filepath),
                    self._infer_content_type(filepath),
                    str(row.get('Review Status', '') or 'Translated'),
                    str(row.get('Details', '') or ''),
                ))

        for r_idx, (page_name, content_type, review_status, details) in enumerate(
            review_rows,
            start=1,
        ):
            review_sheet.write(r_idx, 0, page_name, cell_fmt)
            review_sheet.write(r_idx, 1, content_type, cell_fmt)
            review_sheet.write_blank(r_idx, 2, None, cell_fmt)
            review_sheet.write_blank(r_idx, 3, None, cell_fmt)
            status_format = (
                error_fmt if review_status == 'Failed' else translated_review_fmt
            )
            review_sheet.write(r_idx, 4, review_status, status_format)
            review_sheet.write(r_idx, 5, details, cell_fmt)

        if review_rows:
            last_review_row = len(review_rows)
            status_options = [
                'Translated',
                'Student Reviewed',
                'Professionally Reviewed',
                'Failed',
            ]
            review_sheet.data_validation(1, 4, last_review_row, 4, {
                'validate': 'list',
                'source': status_options,
                'input_title': 'Review Status',
                'input_message': 'Select the current review status.'
            })
            review_sheet.conditional_format(1, 4, last_review_row, 4, {
                'type': 'cell', 'criteria': '==', 'value': '"Translated"',
                'format': translated_review_fmt
            })
            review_sheet.conditional_format(1, 4, last_review_row, 4, {
                'type': 'cell', 'criteria': '==', 'value': '"Student Reviewed"',
                'format': student_review_fmt
            })
            review_sheet.conditional_format(1, 4, last_review_row, 4, {
                'type': 'cell', 'criteria': '==', 'value': '"Professionally Reviewed"',
                'format': professional_review_fmt
            })
            review_sheet.conditional_format(1, 4, last_review_row, 4, {
                'type': 'cell', 'criteria': '==', 'value': '"Failed"',
                'format': error_fmt
            })
            review_sheet.autofilter(0, 0, last_review_row, 5)

        # Office round-trip outcomes. Retried files appear once with their final
        # outcome so every DOCX/XLSX has one authoritative report row.
        office_documents_df = df[
            df['Event Type'] == 'Office Document Outcome'
        ].copy()
        if not office_documents_df.empty:
            office_documents_df = office_documents_df.sort_values(
                by='Timestamp',
                na_position='first',
            ).drop_duplicates(subset=['File Path'], keep='last')
            office_sheet = workbook.add_worksheet('Office Documents')
            office_sheet.freeze_panes(1, 0)
            office_sheet.set_column('A:A', 38)
            office_sheet.set_column('B:C', 18)
            office_sheet.set_column('D:E', 22)
            office_sheet.set_column('F:F', 80)
            office_sheet.set_column('G:G', 60)
            office_sheet.write_row(
                'A1',
                [
                    'File Name',
                    'Document Type',
                    'Outcome',
                    'Translated Text Nodes',
                    'Translated XML Parts',
                    'File Path',
                    'Details',
                ],
                header_fmt,
            )
            for row_index, (_, row) in enumerate(
                office_documents_df.iterrows(),
                start=1,
            ):
                status = str(row.get('Status', '') or '')
                status_format = cell_fmt
                if status == 'Success':
                    status_format = success_fmt
                elif status == 'Failed':
                    status_format = error_fmt
                elif status == 'Skipped':
                    status_format = warning_fmt
                office_sheet.write(row_index, 0, str(row.get('File Name', '')), cell_fmt)
                office_sheet.write(row_index, 1, str(row.get('Document Type', '')), cell_fmt)
                office_sheet.write(row_index, 2, status, status_format)
                office_sheet.write(
                    row_index,
                    3,
                    int(row.get('Translated Nodes', 0) or 0),
                    cell_fmt,
                )
                office_sheet.write(
                    row_index,
                    4,
                    int(row.get('Translated XML Parts', 0) or 0),
                    cell_fmt,
                )
                office_sheet.write(row_index, 5, str(row.get('File Path', '')), cell_fmt)
                office_sheet.write(row_index, 6, str(row.get('Message', '')), cell_fmt)
            office_sheet.autofilter(0, 0, len(office_documents_df), 6)

        # SHEET 6: Link Actions (Consolidated)
        action_links_df = df[df['Event Type'].isin(['Mapped Link', 'Google Link Stripped', 'Skipped Link', 'Commented Link', 'Obsolete Link'])].copy()
        
        if not action_links_df.empty:
            action_sheet = workbook.add_worksheet('Link Actions')
            action_sheet.set_column('A:A', 25)
            action_sheet.set_column('B:B', 30)
            action_sheet.set_column('C:C', 60)
            action_sheet.set_column('D:D', 60)
            action_sheet.set_column('E:E', 40)
            
            action_sheet.write('A1', 'Event Type', header_fmt)
            action_sheet.write('B1', 'Page Name', header_fmt)
            action_sheet.write('C1', 'Original URL', header_fmt)
            action_sheet.write('D1', 'Clean URL', header_fmt)
            action_sheet.write('E1', 'Notes / Comments', header_fmt)
            
            r_idx = 1
            for idx, row in action_links_df.iterrows():
                event_type = str(row['Event Type'])
                loc = str(row['File Name'])
                msg_val = str(row['Message'])
                
                orig_url = ""
                clean_url = ""
                notes = ""
                
                if event_type in ['Mapped Link', 'Google Link Stripped']:
                    parts = msg_val.split(' | ', 1)
                    orig_url = parts[0] if len(parts) > 0 else ""
                    clean_url = parts[1] if len(parts) > 1 else ""
                    if event_type == 'Google Link Stripped':
                        notes = "FIX EN Course"
                elif event_type == 'Skipped Link':
                    orig_url = msg_val
                elif event_type in ['Commented Link', 'Obsolete Link']:
                    parts = msg_val.split(' | ', 1)
                    orig_url = parts[0] if len(parts) > 0 else ""
                    notes = parts[1] if len(parts) > 1 else ""
                    
                action_sheet.write(r_idx, 0, event_type, cell_fmt)
                action_sheet.write(r_idx, 1, loc, cell_fmt)
                action_sheet.write(r_idx, 2, orig_url, cell_fmt)
                action_sheet.write(r_idx, 3, clean_url, cell_fmt)
                
                if "FIX EN Course" in notes:
                    action_sheet.write(r_idx, 4, notes, warning_fmt)
                else:
                    action_sheet.write(r_idx, 4, notes, cell_fmt)
                    
                r_idx += 1

        # SHEET 7: Commented Links
        commented_links_df = df[df['Event Type'] == 'Commented Link'].copy()

        if not commented_links_df.empty:
            comments_sheet = workbook.add_worksheet('Commented Links')
            comments_sheet.set_column('A:A', 30)
            comments_sheet.set_column('B:B', 60)
            comments_sheet.set_column('C:C', 60)

            comments_sheet.write('A1', 'Page Name', header_fmt)
            comments_sheet.write('B1', 'URL', header_fmt)
            comments_sheet.write('C1', 'Comment', header_fmt)

            for r_idx, (_, row) in enumerate(
                commented_links_df.iterrows(),
                start=1,
            ):
                parts = str(row['Message']).split(' | ', 1)
                link_url = parts[0] if parts else ''
                comment = parts[1] if len(parts) > 1 else ''

                comments_sheet.write(r_idx, 0, str(row['File Name']), cell_fmt)
                comments_sheet.write(r_idx, 1, link_url, cell_fmt)
                comments_sheet.write(r_idx, 2, comment, cell_fmt)

            comments_sheet.autofilter(0, 0, len(commented_links_df), 2)

        # SHEET 8: Missing Alt Texts
        missing_alt_df = df[df['Event Type'] == 'Missing Alt Text'].copy()
        
        if not missing_alt_df.empty:
            alt_sheet = workbook.add_worksheet('Missing Alt Texts')
            alt_sheet.set_column('A:A', 60)
            alt_sheet.set_column('B:B', 60)
            alt_sheet.set_column('C:C', 30)
            
            alt_sheet.write('A1', 'Page Name', header_fmt)
            alt_sheet.write('B1', 'Image Source', header_fmt)
            alt_sheet.write('C1', 'Generated EN Alt Text', header_fmt)
            alt_sheet.write('D1', 'Notes', header_fmt)
            
            r_idx = 1
            for idx, row in missing_alt_df.iterrows():
                alt_sheet.write(r_idx, 0, str(row['File Name']), cell_fmt)
                alt_sheet.write(r_idx, 1, str(row['Message']), cell_fmt)
                
                en_alt = row.get('Generated EN Alt Text', '')
                if pd.isna(en_alt):
                    en_alt = ''
                alt_sheet.write(r_idx, 2, str(en_alt), cell_fmt)
                
                alt_sheet.write(r_idx, 3, "FIX EN Course", warning_fmt)
                r_idx += 1

        if translation_id_registry is not None:
            registry_data = (
                translation_id_registry.to_dict()
                if hasattr(translation_id_registry, "to_dict")
                else dict(translation_id_registry)
            )
            id_sheet = workbook.add_worksheet('Translation IDs')
            id_sheet.freeze_panes(2, 5)
            id_sheet.autofilter(1, 0, max(1, len(registry_data.get('items', [])) + 1), 23)
            id_sheet.set_column('A:A', 24)
            id_sheet.set_column('B:B', 20)
            id_sheet.set_column('C:C', 38)
            id_sheet.set_column('D:D', 60)
            id_sheet.set_column('E:E', 20)
            id_sheet.set_column('F:U', 24)
            id_sheet.set_column('V:V', 20)
            id_sheet.set_column('W:W', 34)
            id_sheet.set_column('X:X', 55)

            static_headers = (
                'Translation ID',
                'Canvas Item Type',
                'Canonical English Title',
                'Package Paths',
                'Local Embed Status',
            )
            for column, value in enumerate(static_headers):
                id_sheet.merge_range(0, column, 1, column, value, header_fmt)

            language_columns = {'EN': 5, 'PTBR': 9, 'SPA': 13, 'FRA': 17}
            evidence_headers = ('Title', 'URL', 'Present', 'ID Status')
            for language, start_column in language_columns.items():
                id_sheet.merge_range(
                    0,
                    start_column,
                    0,
                    start_column + 3,
                    language,
                    header_fmt,
                )
                for offset, value in enumerate(evidence_headers):
                    id_sheet.write(1, start_column + offset, value, header_fmt)

            trailing_headers = (
                'Overall Audit Status',
                'Original Value Backup',
                'Detail',
            )
            for offset, value in enumerate(trailing_headers, 21):
                id_sheet.merge_range(0, offset, 1, offset, value, header_fmt)

            def overall_status(item):
                instances = item.get('instances', {})
                statuses = [
                    str(instance.get('id_status', '')).casefold()
                    for instance in instances.values()
                ]
                presences = [
                    str(instance.get('presence', '')).casefold()
                    for instance in instances.values()
                ]
                if item.get('retired') or any(status in {'unmatched', 'duplicate'} for status in statuses):
                    return 'Unmatched'
                if any('conflict' in status for status in statuses):
                    return 'ID Conflict'
                if any(status in {'needs review', 'write failed'} for status in statuses):
                    return 'Canvas Review'
                if 'audit only' in statuses:
                    return 'Audit Only'
                if 'missing' in presences:
                    return 'Missing Language'
                produced = [
                    instance
                    for instance in instances.values()
                    if instance.get('presence') not in {'not_translated', 'not_checked'}
                ]
                if produced and all(
                    str(instance.get('id_status', '')).casefold()
                    in {'verified', 'correct', 'skipped'}
                    for instance in produced
                ):
                    return 'Complete'
                return 'Not Yet Translated'

            for row_index, item in enumerate(registry_data.get('items', []), 2):
                placement = item.get('placement', '')
                embed_status = item.get('local_embed_status') or (
                    'Skipped by design'
                    if placement in {'registry_only', 'module_meta_audit', 'module_item_audit', 'canvas_display_filename'}
                    else 'Pending'
                )
                row_values = [
                    item.get('translation_id', ''),
                    item.get('item_type', ''),
                    item.get('source_title', ''),
                    '\n'.join(item.get('package_paths', [])),
                    embed_status,
                ]
                for language in ('EN', 'PTBR', 'SPA', 'FRA'):
                    instance = item.get('instances', {}).get(language, {})
                    row_values.extend((
                        instance.get('title') or '',
                        instance.get('url') or '',
                        instance.get('presence') or '',
                        instance.get('id_status') or '',
                    ))
                evidence_details = [
                    f"{language}: {instance['detail']}"
                    for language, instance in item.get('instances', {}).items()
                    if instance.get('detail')
                ]
                row_values.extend((
                    overall_status(item),
                    item.get('original_value_backup') or item.get('rollback_artifact') or '',
                    '\n'.join(filter(None, [item.get('detail'), *evidence_details])),
                ))
                for column, value in enumerate(row_values):
                    id_sheet.write(row_index, column, value, cell_fmt)

        workbook.close()

        sheets_to_remove = set(excluded_sheets or [])
        if sheets_to_remove:
            from openpyxl import load_workbook

            focused_workbook = load_workbook(excel_path)
            for sheet_name in sheets_to_remove:
                if sheet_name in focused_workbook.sheetnames:
                    focused_workbook.remove(focused_workbook[sheet_name])
            focused_workbook.save(excel_path)

        msg_success = f"Excel successfully created: {excel_path}"
        print(f"[DashboardGenerator] {msg_success}")
        _log_func(msg_success)
        return excel_path
