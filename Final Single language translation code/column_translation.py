import os
import json
import re
import pandas as pd
from pathlib import Path
import logging
from datetime import datetime
import shutil
from openpyxl import load_workbook
from openpyxl.utils.dataframe import dataframe_to_rows
import urllib.parse

try:
    import openpyxl
except ImportError:
    print("Warning: openpyxl package is required for Excel operations.")
    print("Install it using: pip install openpyxl")
    exit(1)

logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)


class PowerBIColumnTranslator:
    def __init__(self):
        self.pbip_path = ""
        self.semantic_model_path = None
        self.report_path = None
        self.backup_created = False
        self.translation_map = {}
        self.reverse_translation_map = {}  
        self.translation_json_path = None

    def _load_translation_map(self, json_path: str) -> None:
        """Load translation mapping from a JSON file (key: source name, value: translated display name)."""
        try:
            with open(json_path, 'r', encoding='utf-8') as f:
                self.translation_map = json.load(f)
            self.translation_json_path = json_path
            
            self.reverse_translation_map = {v: k for k, v in self.translation_map.items()}
            
            logger.info(f"Loaded translation map from {json_path} with {len(self.translation_map)} entries")
        except FileNotFoundError:
            raise FileNotFoundError(f"Translation JSON not found at: {json_path}")
        except json.JSONDecodeError as e:
            raise ValueError(f"Invalid JSON in translation file: {e}")

    def get_user_inputs(self):
        """Get inputs: PBIP path and translation JSON only. Translate all columns from the map."""
        print("=" * 60)
        print("Power BI Column Translator (Fixed Filter Support)")
        print("=" * 60)
        print("This tool preserves source column references in M queries")
        print("and updates display names, DAX references, and filter expressions.")
        print()

        while True:
            self.pbip_path = input("Enter the path to your PBIP report folder: ").strip().strip('"')
            pbip_path_obj = Path(self.pbip_path)

            if pbip_path_obj.exists():
                semantic_folders = list(pbip_path_obj.glob("*.SemanticModel"))
                if semantic_folders:
                    self.semantic_model_path = semantic_folders[0]
                    print(f"Found semantic model: {self.semantic_model_path.name}")
                    break
                else:
                    print("No .SemanticModel folder found in this directory")
                    continue
            else:
                print(f"Path not found: {self.pbip_path}")
                print("Please check the path and try again")
                continue

        report_folders = list(pbip_path_obj.glob("*.Report"))
        if report_folders:
            self.report_path = report_folders[0]
            print(f"Found report: {self.report_path.name}")

        default_translation_path = Path.cwd() / 'translation.json'
        translation_prompt = f"Enter translation JSON path [{default_translation_path}]: "
        translation_json_path = input(translation_prompt).strip().strip('"')
        if not translation_json_path:
            translation_json_path = str(default_translation_path)

        self._load_translation_map(translation_json_path)

        print(f"\n--- Configuration ---")
        print(f"PBIP Path: {self.pbip_path}")
        print(f"Translation entries: {len(self.translation_map)}")
        print("Operation: Translate all column display names using translation JSON map")
        print("Note: Source column references will be preserved in M queries")
        print(f"Translation file: {self.translation_json_path}")

    def create_backup(self):
        """Create backup of important files"""
        try:
            timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            backup_folder = Path(self.pbip_path) / f"backup_column_translate_{timestamp}"
            backup_folder.mkdir(exist_ok=True)

            if self.semantic_model_path:
                semantic_backup = backup_folder / "SemanticModel"
                shutil.copytree(self.semantic_model_path, semantic_backup)
                logger.info(f"Backed up semantic model to {semantic_backup}")

            if self.report_path:
                report_backup = backup_folder / "Report"
                shutil.copytree(self.report_path, report_backup)
                logger.info(f"Backed up report to {report_backup}")

            self.backup_created = True
            logger.info(f"Complete backup created: {backup_folder}")
            return backup_folder

        except Exception as e:
            logger.error(f"Failed to create backup: {e}")
            return None

    def is_source_reference_line(self, line):
        """Check if a line contains source data references that should be preserved"""
        source_indicators = [
            'Source =',
            'Source{',
            '.xlsx',
            '.csv',
            '[Data]',
            'Excel.Workbook',
            'Csv.Document',
            'Worksheet=',
            'File.Contents',
            'sourceColumn:',  # Critical: preserve source column references
            'Promoted Headers',
            'Changed Type',
            '#"',  # M query step names
            'Table.TransformColumnTypes',
            'Table.PromoteHeaders',
            'Table.RenameColumns',
            'let',  # M query start
            'in ',  # M query end
            '= Table.',  # Table operations
            '= #"'  # Step references
        ]

        line_stripped = line.strip()
        return any(indicator in line_stripped for indicator in source_indicators)

    def is_in_partition_section(self, lines, current_index):
        """Check if current line is within a partition (M query) section"""
        for i in range(current_index, -1, -1):
            line = lines[i].strip()
            if line.startswith('partition '):
                return True
            elif line.startswith('column ') or line.startswith('measure ') or line.startswith('table '):
                return False
        return False

    def safe_column_name(self, name: str) -> str:
        """Return column name without adding quotes (prevent visuals from breaking)."""
        return name

    def decode_unicode_escapes(self, text):
        """Decode unicode escape sequences in filter strings"""
        try:
            if '\\\\u' in text:
                text = text.replace('\\\\u', '\\u')
            
            return text.encode('utf-8').decode('unicode_escape')
        except Exception as e:
            logger.warning(f"Could not decode unicode escapes in: {text}, error: {e}")
            return text

    def encode_unicode_escapes(self, text):
        """Encode unicode characters to escape sequences for JSON"""
        try:
            result = ""
            for char in text:
                if ord(char) > 127:
                    result += f"\\\\u{ord(char):04x}"
                else:
                    result += char
            return result
        except Exception as e:
            logger.warning(f"Could not encode unicode escapes for: {text}, error: {e}")
            return text

    def translate_filter_expression_deep(self, obj, path="root"):
        """Deep translation of filter expressions with proper handling of nested structures"""
        if isinstance(obj, dict):
            new_obj = {}
            
            for key, value in obj.items():
                if key == "Entity" and isinstance(value, str):
                    decoded_entity = self.decode_unicode_escapes(value)
                    
                    translated = False
                    for old_name, new_name in self.translation_map.items():
                        if decoded_entity == old_name or decoded_entity.endswith(f"_{old_name}") or old_name in decoded_entity:
                            new_obj[key] = self.encode_unicode_escapes(new_name)
                            logger.info(f"Translated Entity at {path}: {decoded_entity} → {new_name}")
                            translated = True
                            break
                    
                    if not translated:
                        new_obj[key] = value
                        
                elif key == "Property" and isinstance(value, str):
                    translated = False
                    for old_name, new_name in self.translation_map.items():
                        if value == old_name:
                            new_obj[key] = new_name
                            logger.info(f"Translated Property at {path}: {old_name} → {new_name}")
                            translated = True
                            break
                    
                    if not translated:
                        new_obj[key] = value
                        
                else:
                    new_obj[key] = self.translate_filter_expression_deep(value, f"{path}.{key}")
                    
            return new_obj
            
        elif isinstance(obj, list):
            return [self.translate_filter_expression_deep(item, f"{path}[{i}]") 
                   for i, item in enumerate(obj)]
        else:
            return obj

    def update_visual_filters_enhanced(self, visual_config):
        """Enhanced filter update with deep translation support"""
        filters_updated = False
        
        if 'filters' in visual_config and visual_config['filters']:
            try:
                # Parse the filters JSON string
                if isinstance(visual_config['filters'], str):
                    if visual_config['filters'].strip() == "[]":
                        return False  # Empty filters
                    filters = json.loads(visual_config['filters'])
                else:
                    filters = visual_config['filters']
                
                # Deep translate each filter
                updated_filters = []
                for i, filter_item in enumerate(filters):
                    updated_filter = self.translate_filter_expression_deep(filter_item, f"filter[{i}]")
                    updated_filters.append(updated_filter)
                    
                    # Check if anything changed
                    if json.dumps(updated_filter, sort_keys=True) != json.dumps(filter_item, sort_keys=True):
                        filters_updated = True
                
                # Update the filters back to JSON string if it was originally a string
                if isinstance(visual_config['filters'], str):
                    visual_config['filters'] = json.dumps(updated_filters, ensure_ascii=False, separators=(',', ':'))
                else:
                    visual_config['filters'] = updated_filters
                    
            except json.JSONDecodeError as e:
                logger.warning(f"Could not parse filter JSON: {e}")
            except Exception as e:
                logger.warning(f"Error updating filters: {e}")
        
        return filters_updated

    def is_m_query_section(self, lines, current_index):
        """Check if current line is within an M query section that should preserve original column names"""
        # First check if this is a calculated table partition
        if self.is_calculated_table_partition(lines, current_index):
            return False  # Calculated tables should translate column references
        
        # Look backwards to find if we're in a regular M query partition
        for i in range(current_index, max(0, current_index - 30), -1):
            line = lines[i].strip()
            if line.startswith('partition '):
                # Now check if we're still within this partition's M query
                for j in range(i + 1, min(len(lines), current_index + 10)):
                    check_line = lines[j].strip()
                    if check_line.startswith(('table ', 'column ', 'measure ', 'hierarchy ')):
                        return False  # We've left the partition section
                return True
            elif line.startswith(('table ', 'column ', 'measure ', 'hierarchy ')) and i < current_index:
                return False
        return False

    def is_calculated_table_partition(self, lines, current_index):
        """Check if we're in a calculated table partition (not a source data partition)"""
        # Look backwards to find the partition line
        for i in range(current_index, max(0, current_index - 10), -1):
            line = lines[i].strip()
            if line.startswith('partition ') and '= calculated' in line:
                return True
            elif line.startswith('partition ') and '= calculated' not in line:
                return False
        return False

    def translate_selectcolumns_expression(self, content):
        """Translate column names in SELECTCOLUMNS expressions - both output names and column references"""
        translation_count = 0
        
        # Pattern to match SELECTCOLUMNS with its full content
        selectcolumns_pattern = r'SELECTCOLUMNS\s*\([^)]+(?:\([^)]*\)[^)]*)*\)'
        
        def replace_in_selectcolumns(match):
            nonlocal translation_count
            selectcolumns_content = match.group(0)
            original_content = selectcolumns_content
            
            for old_name, new_name in self.translation_map.items():
                # Pattern 1: Translate output column names (first parameter in each pair)
                # Match: "OutputColumnName", Table[ColumnName]
                output_pattern = rf'"({re.escape(old_name)})"(\s*,\s*[A-Za-z0-9_]+\[[^\]]+\])'
                selectcolumns_content = re.sub(
                    output_pattern, 
                    f'"{new_name}"\\2', 
                    selectcolumns_content, 
                    flags=re.IGNORECASE
                )
                
                # Pattern 2: Translate column references (second parameter in each pair)
                # Match: Table[ColumnName] where ColumnName needs translation
                column_ref_pattern = rf'([A-Za-z0-9_]+)\[{re.escape(old_name)}\]'
                selectcolumns_content = re.sub(
                    column_ref_pattern, 
                    f'\\1[{new_name}]', 
                    selectcolumns_content, 
                    flags=re.IGNORECASE
                )
            
            if selectcolumns_content != original_content:
                translation_count += 1
                logger.info(f"Translated SELECTCOLUMNS expression")
                
            return selectcolumns_content
        
        updated_content = re.sub(selectcolumns_pattern, replace_in_selectcolumns, content, flags=re.IGNORECASE | re.DOTALL)
        return updated_content, translation_count

    def update_tmdl_files(self):
        """Update all tables' .tmdl files using translation map, with proper source preservation"""
        logger.info("Updating .tmdl files with translation map...")

        tables_folder = self.semantic_model_path / "definition" / "tables"
        tmdl_files = list(tables_folder.glob("*.tmdl"))
        if not tmdl_files:
            logger.error("No .tmdl files found under definition/tables")
            return False

        any_updated = False
        translation_count = 0

        for tmdl_file in tmdl_files:
            try:
                with open(tmdl_file, 'r', encoding='utf-8') as f:
                    content = f.read()

                original_content = content
                
                # First, handle SELECTCOLUMNS expressions
                content, selectcolumns_translations = self.translate_selectcolumns_expression(content)
                file_translation_count = selectcolumns_translations
                
                lines = content.split('\n')
                updated_lines = []

                for i, line in enumerate(lines):
                    updated_line = line
                    
                    # CRITICAL: Skip if this is a source reference line OR we're in an M query section
                    if self.is_source_reference_line(line) or self.is_m_query_section(lines, i):
                        updated_lines.append(updated_line)
                        continue

                    # CRITICAL: Always preserve sourceColumn references
                    if 'sourceColumn:' in line.lower():
                        updated_lines.append(updated_line)
                        continue

                    # Process column definitions (only the column declaration, not sourceColumn)
                    if line.strip().startswith('column '):
                        for old_name, new_name in self.translation_map.items():
                            # Match column definition line with proper indentation preservation
                            column_pattern = rf'^(\s*)column\s+["\']?{re.escape(old_name)}["\']?(\s*)$'
                            match = re.match(column_pattern, line, re.IGNORECASE)
                            
                            if match:
                                indent = match.group(1)
                                trailing = match.group(2) if match.group(2) else ''
                                safe_name = self.safe_column_name(new_name)
                                updated_line = f"{indent}column {safe_name}{trailing}"
                                logger.info(f"[{tmdl_file.name}] Translated column: {old_name} → {new_name}")
                                file_translation_count += 1
                                break

                    # Process name properties within columns (display names only)
                    elif 'name:' in line.lower() and not line.strip().startswith('//'):
                        for old_name, new_name in self.translation_map.items():
                            # Match name property line
                            name_pattern = rf'^(\s*)name:\s*["\']?{re.escape(old_name)}["\']?(\s*)$'
                            match = re.match(name_pattern, line, re.IGNORECASE)
                            
                            if match:
                                indent = match.group(1)
                                trailing = match.group(2) if match.group(2) else ''
                                safe_name = self.safe_column_name(new_name)
                                updated_line = f"{indent}name: {safe_name}{trailing}"
                                logger.info(f"[{tmdl_file.name}] Translated name property: {old_name} → {new_name}")
                                file_translation_count += 1
                                break

                    # Process hierarchy definitions
                    elif line.strip().startswith('hierarchy '):
                        original_line = line
                        for old_name, new_name in self.translation_map.items():
                            # Pattern 1: Direct hierarchy name match with "Hierarchy" suffix
                            if f"'{old_name} Hierarchy'" in line:
                                updated_line = line.replace(f"'{old_name} Hierarchy'", f"'{new_name}_हायरार्की'")
                                logger.info(f"[{tmdl_file.name}] Translated hierarchy: {old_name} Hierarchy → {new_name}_हायरार्की")
                                file_translation_count += 1
                                break
                            # Pattern 2: Match individual words in hierarchy names
                            hierarchy_pattern = rf"hierarchy\s+'([^']*)"
                            match = re.search(hierarchy_pattern, line)
                            if match:
                                hierarchy_name = match.group(1)
                                translated_name = hierarchy_name
                                # Replace parts of the hierarchy name
                                if old_name in hierarchy_name:
                                    translated_name = translated_name.replace(old_name, new_name)
                                    if 'Hierarchy' in translated_name:
                                        translated_name = translated_name.replace('Hierarchy', 'हायरार्की')
                                    if translated_name != hierarchy_name:
                                        updated_line = line.replace(f"'{hierarchy_name}'", f"'{translated_name}'")
                                        logger.info(f"[{tmdl_file.name}] Translated hierarchy: {hierarchy_name} → {translated_name}")
                                        file_translation_count += 1
                                        break

                    # Process level definitions within hierarchies  
                    elif line.strip().startswith('level '):
                        for old_name, new_name in self.translation_map.items():
                            # Match level definition line
                            level_pattern = rf'^(\s*)level\s+{re.escape(old_name)}(\s*)$'
                            match = re.match(level_pattern, line, re.IGNORECASE)
                            
                            if match:
                                indent = match.group(1)
                                trailing = match.group(2) if match.group(2) else ''
                                updated_line = f"{indent}level {new_name}{trailing}"
                                logger.info(f"[{tmdl_file.name}] Translated level: {old_name} → {new_name}")
                                file_translation_count += 1
                                break

                    # Process column references within level definitions (NOT sourceColumn)
                    elif 'column:' in line.lower() and 'sourceColumn:' not in line.lower() and not line.strip().startswith('//'):
                        for old_name, new_name in self.translation_map.items():
                            # Match column: property in hierarchy levels
                            column_ref_pattern = rf'^(\s*)column:\s*{re.escape(old_name)}(\s*)$'
                            match = re.match(column_ref_pattern, line, re.IGNORECASE)
                            
                            if match:
                                indent = match.group(1)
                                trailing = match.group(2) if match.group(2) else ''
                                updated_line = f"{indent}column: {new_name}{trailing}"
                                logger.info(f"[{tmdl_file.name}] Translated column reference: {old_name} → {new_name}")
                                file_translation_count += 1
                                break

                    updated_lines.append(updated_line)

                # Join lines back and handle DAX references
                content = '\n'.join(updated_lines)
                lines = content.split('\n')

                # Update DAX references in measures and calculated columns (NOT in M queries)
                for i, line in enumerate(lines):
                    if not self.is_source_reference_line(line) and not self.is_m_query_section(lines, i):
                        original_line = line
                        for old_name, new_name in self.translation_map.items():
                            # Match [ColumnName] references in DAX
                            dax_pattern = rf'\[{re.escape(old_name)}\]'
                            if re.search(dax_pattern, line, re.IGNORECASE):
                                line = re.sub(dax_pattern, f'[{new_name}]', line, flags=re.IGNORECASE)
                                if line != original_line:
                                    logger.info(f"[{tmdl_file.name}] Updated DAX reference: [{old_name}] → [{new_name}]")
                                    file_translation_count += 1
                        lines[i] = line

                content = '\n'.join(lines)

                if content != original_content:
                    with open(tmdl_file, 'w', encoding='utf-8') as f:
                        f.write(content)
                    any_updated = True
                    translation_count += file_translation_count
                    logger.info(f"Updated {tmdl_file.name} with {file_translation_count} translations")

            except Exception as e:
                logger.error(f"Error updating {tmdl_file}: {e}")

        logger.info(f"Total translations applied: {translation_count}")
        return any_updated
        """Update all tables' .tmdl files using translation map, with proper formatting"""
        logger.info("Updating .tmdl files with translation map...")

        tables_folder = self.semantic_model_path / "definition" / "tables"
        tmdl_files = list(tables_folder.glob("*.tmdl"))
        if not tmdl_files:
            logger.error("No .tmdl files found under definition/tables")
            return False

        any_updated = False
        translation_count = 0

        for tmdl_file in tmdl_files:
            try:
                with open(tmdl_file, 'r', encoding='utf-8') as f:
                    content = f.read()

                original_content = content
                
                # After loading content and before processing lines:
                content, selectcolumns_translations = self.translate_selectcolumns_expression(content)
                file_translation_count = selectcolumns_translations
                
                lines = content.split('\n')
                updated_lines = []

                for i, line in enumerate(lines):
                    updated_line = line
                    
                    # Skip if this is a source reference line (but allow DAX translations)
                    if self.is_source_reference_line(line):
                        updated_lines.append(updated_line)
                        continue

                    # Process column definitions
                    if line.strip().startswith('column '):
                        for old_name, new_name in self.translation_map.items():
                            # Match column definition line with proper indentation preservation
                            column_pattern = rf'^(\s*)column\s+["\']?{re.escape(old_name)}["\']?(\s*)$'
                            match = re.match(column_pattern, line, re.IGNORECASE)
                            
                            if match:
                                indent = match.group(1)
                                trailing = match.group(2) if match.group(2) else ''
                                safe_name = self.safe_column_name(new_name)
                                updated_line = f"{indent}column {safe_name}{trailing}"
                                logger.info(f"[{tmdl_file.name}] Translated column: {old_name} → {new_name}")
                                file_translation_count += 1
                                break

                    # Process name properties within columns
                    elif 'name:' in line.lower() and not line.strip().startswith('//'):
                        for old_name, new_name in self.translation_map.items():
                            # Match name property line
                            name_pattern = rf'^(\s*)name:\s*["\']?{re.escape(old_name)}["\']?(\s*)$'
                            match = re.match(name_pattern, line, re.IGNORECASE)
                            
                            if match:
                                indent = match.group(1)
                                trailing = match.group(2) if match.group(2) else ''
                                safe_name = self.safe_column_name(new_name)
                                updated_line = f"{indent}name: {safe_name}{trailing}"
                                logger.info(f"[{tmdl_file.name}] Translated name property: {old_name} → {new_name}")
                                file_translation_count += 1
                                break

                    # Process hierarchy definitions
                    elif line.strip().startswith('hierarchy '):
                        original_line = line
                        for old_name, new_name in self.translation_map.items():
                            # Pattern 1: Direct hierarchy name match with "Hierarchy" suffix
                            if f"'{old_name} Hierarchy'" in line:
                                updated_line = line.replace(f"'{old_name} Hierarchy'", f"'{new_name}_हायरार्की'")
                                logger.info(f"[{tmdl_file.name}] Translated hierarchy: {old_name} Hierarchy → {new_name}_हायरार्की")
                                file_translation_count += 1
                                break
                            # Pattern 2: Match individual words in hierarchy names
                            hierarchy_pattern = rf"hierarchy\s+'([^']*)"
                            match = re.search(hierarchy_pattern, line)
                            if match:
                                hierarchy_name = match.group(1)
                                translated_name = hierarchy_name
                                # Replace parts of the hierarchy name
                                if old_name in hierarchy_name:
                                    translated_name = translated_name.replace(old_name, new_name)
                                    if 'Hierarchy' in translated_name:
                                        translated_name = translated_name.replace('Hierarchy', 'हायरार्की')
                                    if translated_name != hierarchy_name:
                                        updated_line = line.replace(f"'{hierarchy_name}'", f"'{translated_name}'")
                                        logger.info(f"[{tmdl_file.name}] Translated hierarchy: {hierarchy_name} → {translated_name}")
                                        file_translation_count += 1
                                        break

                    # Process level definitions within hierarchies  
                    elif line.strip().startswith('level '):
                        for old_name, new_name in self.translation_map.items():
                            # Match level definition line
                            level_pattern = rf'^(\s*)level\s+{re.escape(old_name)}(\s*)$'
                            match = re.match(level_pattern, line, re.IGNORECASE)
                            
                            if match:
                                indent = match.group(1)
                                trailing = match.group(2) if match.group(2) else ''
                                updated_line = f"{indent}level {new_name}{trailing}"
                                logger.info(f"[{tmdl_file.name}] Translated level: {old_name} → {new_name}")
                                file_translation_count += 1
                                break

                    # Process column references within level definitions
                    elif 'column:' in line.lower() and not line.strip().startswith('//'):
                        for old_name, new_name in self.translation_map.items():
                            # Match column: property in hierarchy levels
                            column_ref_pattern = rf'^(\s*)column:\s*{re.escape(old_name)}(\s*)$'
                            match = re.match(column_ref_pattern, line, re.IGNORECASE)
                            
                            if match:
                                indent = match.group(1)
                                trailing = match.group(2) if match.group(2) else ''
                                updated_line = f"{indent}column: {new_name}{trailing}"
                                logger.info(f"[{tmdl_file.name}] Translated column reference: {old_name} → {new_name}")
                                file_translation_count += 1
                                break

                    updated_lines.append(updated_line)

                # Join lines back and handle DAX references
                content = '\n'.join(updated_lines)
                lines = content.split('\n')

                # Update DAX references in measures and calculated columns
                for i, line in enumerate(lines):
                    if not self.is_source_reference_line(line):
                        original_line = line
                        for old_name, new_name in self.translation_map.items():
                            # Match [ColumnName] references in DAX
                            dax_pattern = rf'\[{re.escape(old_name)}\]'
                            if re.search(dax_pattern, line, re.IGNORECASE):
                                line = re.sub(dax_pattern, f'[{new_name}]', line, flags=re.IGNORECASE)
                                if line != original_line:
                                    logger.info(f"[{tmdl_file.name}] Updated DAX reference: [{old_name}] → [{new_name}]")
                                    file_translation_count += 1
                        lines[i] = line

                # Update DAX expressions in partition sections (like SELECTCOLUMNS)
                for i, line in enumerate(lines):
                    if not self.is_source_reference_line(line):
                        original_line = line
                        for old_name, new_name in self.translation_map.items():
                            # Match SELECTCOLUMNS parameter strings
                            selectcolumns_pattern = rf'"({re.escape(old_name)})"'
                            if re.search(selectcolumns_pattern, line, re.IGNORECASE):
                                line = re.sub(selectcolumns_pattern, f'"{new_name}"', line, flags=re.IGNORECASE)
                                if line != original_line:
                                    logger.info(f"[{tmdl_file.name}] Updated SELECTCOLUMNS parameter: \"{old_name}\" → \"{new_name}\"")
                                    file_translation_count += 1
                        lines[i] = line

                content = '\n'.join(lines)

                if content != original_content:
                    with open(tmdl_file, 'w', encoding='utf-8') as f:
                        f.write(content)
                    any_updated = True
                    translation_count += file_translation_count
                    logger.info(f"Updated {tmdl_file.name} with {file_translation_count} translations")

            except Exception as e:
                logger.error(f"Error updating {tmdl_file}: {e}")

        logger.info(f"Total translations applied: {translation_count}")
        return any_updated
        """Update all tables' .tmdl files using translation map, with proper formatting"""
        logger.info("Updating .tmdl files with translation map...")

        tables_folder = self.semantic_model_path / "definition" / "tables"
        tmdl_files = list(tables_folder.glob("*.tmdl"))
        if not tmdl_files:
            logger.error("No .tmdl files found under definition/tables")
            return False

        any_updated = False
        translation_count = 0

        for tmdl_file in tmdl_files:
            try:
                with open(tmdl_file, 'r', encoding='utf-8') as f:
                    content = f.read()

                original_content = content
                
                # After loading content and before processing lines:
                content, selectcolumns_translations = self.translate_selectcolumns_expression(content)
                file_translation_count = selectcolumns_translations
                
                lines = content.split('\n')
                updated_lines = []

                for i, line in enumerate(lines):
                    updated_line = line
                    
                    # Skip if this is a source reference line (but allow DAX translations)
                    if self.is_source_reference_line(line):
                        updated_lines.append(updated_line)
                        continue

                    # Process column definitions
                    if line.strip().startswith('column '):
                        for old_name, new_name in self.translation_map.items():
                            # Match column definition line with proper indentation preservation
                            column_pattern = rf'^(\s*)column\s+["\']?{re.escape(old_name)}["\']?(\s*)$'
                            match = re.match(column_pattern, line, re.IGNORECASE)
                            
                            if match:
                                indent = match.group(1)
                                trailing = match.group(2) if match.group(2) else ''
                                safe_name = self.safe_column_name(new_name)
                                updated_line = f"{indent}column {safe_name}{trailing}"
                                logger.info(f"[{tmdl_file.name}] Translated column: {old_name} → {new_name}")
                                file_translation_count += 1
                                break

                    # Process name properties within columns
                    elif 'name:' in line.lower() and not line.strip().startswith('//'):
                        for old_name, new_name in self.translation_map.items():
                            # Match name property line
                            name_pattern = rf'^(\s*)name:\s*["\']?{re.escape(old_name)}["\']?(\s*)$'
                            match = re.match(name_pattern, line, re.IGNORECASE)
                            
                            if match:
                                indent = match.group(1)
                                trailing = match.group(2) if match.group(2) else ''
                                safe_name = self.safe_column_name(new_name)
                                updated_line = f"{indent}name: {safe_name}{trailing}"
                                logger.info(f"[{tmdl_file.name}] Translated name property: {old_name} → {new_name}")
                                file_translation_count += 1
                                break

                    updated_lines.append(updated_line)

                # Join lines back and handle DAX references
                content = '\n'.join(updated_lines)
                lines = content.split('\n')

                # Update DAX references in measures and calculated columns
                for i, line in enumerate(lines):
                    if not self.is_source_reference_line(line):
                        original_line = line
                        for old_name, new_name in self.translation_map.items():
                            # Match [ColumnName] references in DAX
                            dax_pattern = rf'\[{re.escape(old_name)}\]'
                            if re.search(dax_pattern, line, re.IGNORECASE):
                                line = re.sub(dax_pattern, f'[{new_name}]', line, flags=re.IGNORECASE)
                                if line != original_line:
                                    logger.info(f"[{tmdl_file.name}] Updated DAX reference: [{old_name}] → [{new_name}]")
                                    file_translation_count += 1
                        lines[i] = line

                # Update DAX expressions in partition sections (like SELECTCOLUMNS)
                for i, line in enumerate(lines):
                    if not self.is_source_reference_line(line):
                        original_line = line
                        for old_name, new_name in self.translation_map.items():
                            # Match SELECTCOLUMNS parameter strings
                            selectcolumns_pattern = rf'"({re.escape(old_name)})"'
                            if re.search(selectcolumns_pattern, line, re.IGNORECASE):
                                line = re.sub(selectcolumns_pattern, f'"{new_name}"', line, flags=re.IGNORECASE)
                                if line != original_line:
                                    logger.info(f"[{tmdl_file.name}] Updated SELECTCOLUMNS parameter: \"{old_name}\" → \"{new_name}\"")
                                    file_translation_count += 1
                        lines[i] = line

                content = '\n'.join(lines)

                if content != original_content:
                    with open(tmdl_file, 'w', encoding='utf-8') as f:
                        f.write(content)
                    any_updated = True
                    translation_count += file_translation_count
                    logger.info(f"Updated {tmdl_file.name} with {file_translation_count} translations")

            except Exception as e:
                logger.error(f"Error updating {tmdl_file}: {e}")

        logger.info(f"Total translations applied: {translation_count}")
        return any_updated

    def update_all_measures(self):
        """Update measure references across all files using translation map"""
        logger.info("Updating measure references with translations...")

        definition_folder = self.semantic_model_path / "definition"
        updated_files = 0
        translation_count = 0

        # Update all .tmdl files in the definition folder (measures, relationships, etc.)
        for tmdl_file in definition_folder.rglob("*.tmdl"):
            # Skip table files as they're handled separately
            if tmdl_file.parent.name == 'tables':
                continue
                
            try:
                with open(tmdl_file, 'r', encoding='utf-8') as f:
                    content = f.read()

                original_content = content
                file_translation_count = 0

                # Apply patterns for DAX references in measures
                for old_name, new_name in self.translation_map.items():
                    # Table[Column] references in DAX
                    table_col_patterns = [
                        (rf'([A-Za-z0-9_]+)\[{re.escape(old_name)}\]', rf'\1[{new_name}]'),
                        (rf"'([^']+)'\[{re.escape(old_name)}\]", rf"'\1'[{new_name}]"),
                        # RELATED and other DAX functions
                        (rf'(RELATED\s*\(\s*)([A-Za-z0-9_\']+)\[{re.escape(old_name)}\](\s*\))', rf'\1\2[{new_name}]\3'),
                    ]

                    for pattern, replacement in table_col_patterns:
                        matches = list(re.finditer(pattern, content, re.IGNORECASE | re.MULTILINE))
                        for match in reversed(matches):
                            new_text = re.sub(pattern, replacement, match.group(0), flags=re.IGNORECASE)
                            content = content[:match.start()] + new_text + content[match.end():]
                            logger.info(f"Updated measure reference in {tmdl_file.name}: {match.group(0)} → {new_text}")
                            file_translation_count += 1

                # Also update relationship definitions (fromColumn/toColumn) to use translated display names
                def _replace_relationship_column(line: str) -> str:
                    nonlocal file_translation_count
                    stripped = line.lstrip()
                    if not (stripped.startswith('fromColumn:') or stripped.startswith('toColumn:')):
                        return line
                    for old_name, new_name in self.translation_map.items():
                        # Match end-of-line column name after a dot, optionally quoted
                        pattern = rf'(\.)((?:"|")?){re.escape(old_name)}((?:"|")?)\s*$'
                        if re.search(pattern, line, re.IGNORECASE):
                            safe_name = self.safe_column_name(new_name)
                            replacement = f'.{safe_name}'
                            new_line = re.sub(pattern, replacement, line, flags=re.IGNORECASE)
                            if new_line != line:
                                logger.info(f"Updated relationship column in {tmdl_file.name}: {line.strip()} → {new_line.strip()}")
                                file_translation_count += 1
                                return new_line
                    return line

                rel_lines = content.split('\n')
                rel_lines = [_replace_relationship_column(l) for l in rel_lines]
                content = '\n'.join(rel_lines)

                if content != original_content:
                    with open(tmdl_file, 'w', encoding='utf-8') as f:
                        f.write(content)
                    updated_files += 1
                    translation_count += file_translation_count
                    if file_translation_count > 0:
                        logger.info(f"Updated references in {tmdl_file.name} with {file_translation_count} translations")

            except Exception as e:
                logger.error(f"Error updating {tmdl_file}: {e}")

        logger.info(f"Updated {updated_files} files with {translation_count} measure translations")
        return updated_files > 0

    def update_report_json(self):
        """Update report.json file with enhanced translation including deep filter processing"""
        logger.info("Updating report JSON files with enhanced translations...")

        if not self.report_path:
            logger.warning("No report path found, skipping report update")
            return False

        # Find report JSON files
        json_files = list(self.report_path.glob("*.json"))
        if not json_files:
            logger.warning("No JSON files found in report folder")
            return False

        updated_files = 0
        translation_count = 0

        for json_file in json_files:
            try:
                with open(json_file, 'r', encoding='utf-8') as f:
                    content = f.read()

                original_content = content
                
                # First pass: Load as JSON and process structured content
                try:
                    report_obj = json.load(open(json_file, 'r', encoding='utf-8'))
                    file_changes = 0

                    def walk_and_translate(node, path=""):
                        nonlocal file_changes
                        
                        if isinstance(node, dict):
                            for k, v in list(node.items()):
                                current_path = f"{path}.{k}" if path else k
                                
                                # Handle visual config JSON strings
                                if k == 'config' and isinstance(v, str) and v.strip():
                                    try:
                                        config_obj = json.loads(v)
                                        original_config = json.dumps(config_obj, sort_keys=True)
                                        
                                        # Translate within the config
                                        walk_and_translate(config_obj, f"{current_path}_parsed")
                                        
                                        new_config = json.dumps(config_obj, sort_keys=True)
                                        if new_config != original_config:
                                            node[k] = json.dumps(config_obj, ensure_ascii=False, separators=(',', ':'))
                                            file_changes += 1
                                            
                                    except json.JSONDecodeError:
                                        pass  # Skip malformed JSON
                                        
                                # Handle filters with enhanced translation
                                elif k == 'filters':
                                    if self.update_visual_filters_enhanced(node):
                                        file_changes += 1
                                        
                                # Handle regular string values
                                elif isinstance(v, str) and k != 'NativeReferenceName':
                                    original_v = v
                                    
                                    # Handle quoted strings like 'Title text'
                                    if v.startswith("'") and v.endswith("'") and len(v) > 2:
                                        inner_text = v[1:-1]
                                        translated_inner = inner_text
                                        
                                        for old_name, new_name in self.translation_map.items():
                                            translated_inner = re.sub(
                                                rf'\b{re.escape(old_name)}\b', 
                                                new_name, 
                                                translated_inner, 
                                                flags=re.IGNORECASE
                                            )
                                        
                                        if translated_inner != inner_text:
                                            node[k] = f"'{translated_inner}'"
                                            file_changes += 1
                                    
                                    else:
                                        # Regular string translation
                                        translated_v = v
                                        for old_name, new_name in self.translation_map.items():
                                            # Direct replacement
                                            if translated_v == old_name:
                                                translated_v = new_name
                                                break
                                            
                                            # Handle hierarchy references in visuals
                                            if 'Hierarchy' in translated_v or 'hierarchy' in translated_v.lower():
                                                if f"{old_name} Hierarchy" in translated_v:
                                                    translated_v = translated_v.replace(f"{old_name} Hierarchy", f"{new_name}_हायरार्की")
                                                elif f"'{old_name} Hierarchy'" in translated_v:
                                                    translated_v = translated_v.replace(f"'{old_name} Hierarchy'", f"'{new_name}_हायरार्की'")
                                            
                                            # Pattern-based replacement for complex strings
                                            patterns = [
                                                (rf'\b{re.escape(old_name)}\b', new_name),
                                                (rf'(?<=\.){re.escape(old_name)}(?=[\."\'\\]|$)', new_name),
                                                (rf'"{re.escape(old_name)}"', f'"{new_name}"')
                                            ]
                                            
                                            for pattern, replacement in patterns:
                                                new_translated = re.sub(pattern, replacement, translated_v, flags=re.IGNORECASE)
                                                if new_translated != translated_v:
                                                    translated_v = new_translated
                                                    break
                                        
                                        if translated_v != v:
                                            node[k] = translated_v
                                            file_changes += 1
                                
                                else:
                                    # Recursively process nested structures
                                    walk_and_translate(v, current_path)
                                    
                        elif isinstance(node, list):
                            for i, item in enumerate(node):
                                walk_and_translate(item, f"{path}[{i}]")

                    walk_and_translate(report_obj)

                    if file_changes > 0:
                        # Write the updated JSON
                        with open(json_file, 'w', encoding='utf-8') as f:
                            json.dump(report_obj, f, ensure_ascii=False, indent=2)
                        
                        updated_files += 1
                        translation_count += file_changes
                        logger.info(f"Updated {json_file.name} with {file_changes} translations")

                except json.JSONDecodeError as e:
                    logger.error(f"Could not parse JSON file {json_file}: {e}")
                    continue

            except Exception as e:
                logger.error(f"Error updating {json_file}: {e}")

        logger.info(f"Updated {updated_files} JSON files with {translation_count} translations")
        return updated_files > 0

    def validate_changes(self):
        """Enhanced validation that checks translations were applied correctly"""
        logger.info("Validating translation changes...")

        tables_folder = self.semantic_model_path / "definition" / "tables"
        tmdl_files = list(tables_folder.glob("*.tmdl"))
        
        if not tmdl_files:
            return False

        validation_results = {
            'source_references_preserved': False,
            'translations_applied': False,
            'filters_translated': False,
            'json_structure_valid': False,
            'files_checked': 0
        }

        try:
            # Check TMDL files
            for tmdl_file in tmdl_files[:3]:  # Check first 3 files for validation
                with open(tmdl_file, 'r', encoding='utf-8') as f:
                    content = f.read()
                
                validation_results['files_checked'] += 1

                # Check that source references still exist in partition sections
                if any(indicator in content for indicator in ['Source =', 'Excel.Workbook', 'Promoted Headers', 'sourceColumn:']):
                    validation_results['source_references_preserved'] = True

                # Check that at least one translation was applied
                for old_name, new_name in list(self.translation_map.items())[:5]:  # Check first 5 translations
                    if f'column {new_name}' in content or f'name: {new_name}' in content:
                        validation_results['translations_applied'] = True
                        break

            # Check JSON files for filter translations and structure
            if self.report_path:
                json_files = list(self.report_path.glob("*.json"))
                for json_file in json_files[:2]:  # Check first 2 JSON files
                    try:
                        with open(json_file, 'r', encoding='utf-8') as f:
                            report_obj = json.load(f)
                        
                        validation_results['json_structure_valid'] = True
                        
                        # Look for translated names in the JSON structure
                        json_content = json.dumps(report_obj, ensure_ascii=False)
                        for old_name, new_name in list(self.translation_map.items())[:3]:
                            if new_name in json_content:
                                validation_results['filters_translated'] = True
                                break
                                
                    except json.JSONDecodeError:
                        logger.warning(f"JSON structure validation failed for {json_file}")
                        continue
                    except Exception:
                        continue

            logger.info(f"Validation results: {validation_results}")
            return all(validation_results.values())

        except Exception as e:
            logger.error(f"Error validating changes: {e}")
            return False

    def run(self):
        """Main execution method with enhanced error handling"""
        try:
            # Get inputs
            self.get_user_inputs()

            # Show sample translations
            print("\nSample translations that will be applied:")
            for i, (old_name, new_name) in enumerate(list(self.translation_map.items())[:5]):
                print(f"  {old_name} → {new_name}")
            if len(self.translation_map) > 5:
                print(f"  ... and {len(self.translation_map) - 5} more translations")

            # Confirm operation
            print("\n" + "=" * 60)
            print("This operation will:")
            print(f"1. Apply {len(self.translation_map)} column name translations")
            print(f"2. Update DAX references to use new translated names")
            print(f"3. PRESERVE source column references in M queries")
            print(f"4. Update visual references with enhanced filter support")
            print(f"5. Deep translate FILTER expressions with proper unicode handling")
            print()
            confirm = input(f"Proceed with translation? (y/n): ").strip().lower()
            if confirm != 'y':
                print("Operation cancelled.")
                return

            # Create backup
            print("\nCreating backup...")
            backup_path = self.create_backup()
            if not backup_path:
                proceed = input("Backup failed. Continue anyway? (y/n): ").strip().lower()
                if proceed != 'y':
                    print("Operation cancelled.")
                    return

            # Perform updates
            print("\nStarting column translation operations...")

            results = {}
            results['tmdl_updated'] = self.update_tmdl_files()
            results['measures_updated'] = self.update_all_measures()
            results['report_updated'] = self.update_report_json()

            # Validate changes
            validation_passed = self.validate_changes()

            # Show results
            print("\n" + "=" * 60)
            print("TRANSLATION RESULTS")
            print("=" * 60)

            success_count = sum(results.values())
            if success_count > 0:
                print("Column translation completed successfully!")
                print(f"Updated {success_count} components:")

                if results['tmdl_updated']:
                    print("  ✓ Table definitions (.tmdl) - display names translated")
                if results['measures_updated']:
                    print("  ✓ Measure references - DAX translated")
                if results['report_updated']:
                    print("  ✓ Report visuals (JSON) - display references translated")

                if validation_passed:
                    print("  ✓ Source references preserved")
                else:
                    print("  ⚠ Warning: Could not fully validate translation")

                if self.backup_created:
                    print(f"\nBackup created at: {backup_path}")

                print("\nNext steps:")
                print("1. Open Power BI Desktop")
                print("2. Open your .pbip file")
                print("3. Refresh your data (should work without errors)")
                print("4. Verify visuals show the translated column names")
                print("\nKey points:")
                print("• Source still references original English column names")
                print("• Power BI displays the translated names from your JSON")
                print("• DAX formulas use the translated display names")
                print("• No changes needed to your Excel/CSV files")

            else:
                print("No updates were made. Please check:")
                print("- PBIP path is correct")
                print("- Translation JSON file is valid")
                print("- Column names in JSON match your Power BI model")
                print("- File permissions allow modifications")

        except KeyboardInterrupt:
            print("\nOperation cancelled by user.")
        except Exception as e:
            logger.error(f"Error during operation: {e}")
            print(f"\nError: {e}")
            print("Please check the error log and try again.")


def main():
    """Entry point"""
    translator = PowerBIColumnTranslator()
    translator.run()


if __name__ == "__main__":
    main()