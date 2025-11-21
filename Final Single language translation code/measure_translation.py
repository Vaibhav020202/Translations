import os
import yaml
import json
import re
from pathlib import Path
from typing import Dict, List, Any, Optional, Callable, Tuple
import logging
from dataclasses import dataclass, field

# Configure logging
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)

@dataclass
class TMDLFile:
    """Represents a TMDL file with its metadata and content"""
    file_path: Path
    table_name: str
    content: str
    parsed_data: Dict[str, Any] = field(default_factory=dict)
    is_modified: bool = False

@dataclass
class ReportFile:
    """Represents a report.json file with its content"""
    file_path: Path
    content: Dict[str, Any]
    is_modified: bool = False

class PBIPTranslationEditor:
    """Enhanced class for handling PBIP TMDL file operations with translation support"""
    
    def __init__(self, pbip_root_path: str):
        """
        Initialize the PBIP Translation Editor
        
        Args:
            pbip_root_path (str): Path to the root PBIP project directory
        """
        self.pbip_root = Path(pbip_root_path)
        self.semantic_model_path = None
        self.definition_path = None
        self.tables_path = None
        self.report_path = None
        self.report_json_path = None
        
        self.tmdl_files: List[TMDLFile] = []
        self.report_file: Optional[ReportFile] = None
        self.backup_dir = self.pbip_root / "backups"
        
        # Track translations for report.json updates
        self.translation_mapping: Dict[str, str] = {}
        self.applied_translations: List[Tuple[str, str]] = []
        
        self._validate_structure()
        self._load_report_json()
    
    def _validate_structure(self):
        """Validate that the PBIP directory structure exists"""
        semantic_model_folders = list(self.pbip_root.glob("*.SemanticModel"))
        report_folders = list(self.pbip_root.glob("*.Report"))

        if not semantic_model_folders:
            raise FileNotFoundError("SemanticModel folder not found")
        if not report_folders:
            raise FileNotFoundError("Report folder not found")

        self.semantic_model_path = semantic_model_folders[0]
        self.report_path = report_folders[0]
        self.definition_path = self.semantic_model_path / "definition"
        self.tables_path = self.definition_path / "tables"
        self.report_json_path = self.report_path / "report.json"

        logger.info(f"PBIP structure validated at: {self.pbip_root}")
    
    def _load_report_json(self):
        """Load the report.json file"""
        if self.report_json_path and self.report_json_path.exists():
            try:
                with open(self.report_json_path, 'r', encoding='utf-8') as f:
                    content = json.load(f)
                
                self.report_file = ReportFile(
                    file_path=self.report_json_path,
                    content=content
                )
                logger.info("Report.json loaded successfully")
            except Exception as e:
                logger.error(f"Error loading report.json: {e}")
                self.report_file = None
        else:
            logger.warning("report.json not found")
            self.report_file = None
    
    def load_translation_mapping(self, translation_file_path: str) -> bool:
        """
        Load translation mapping from JSON file
        
        Args:
            translation_file_path (str): Path to the translation JSON file
            
        Returns:
            bool: True if loaded successfully, False otherwise
        """
        try:
            with open(translation_file_path, 'r', encoding='utf-8') as f:
                self.translation_mapping = json.load(f)
            
            logger.info(f"Loaded {len(self.translation_mapping)} translations from {translation_file_path}")
            
            # Log sample translations for verification
            sample_keys = list(self.translation_mapping.keys())[:5]
            for key in sample_keys:
                logger.info(f"Translation: '{key}' -> '{self.translation_mapping[key]}'")
            
            return True
        except Exception as e:
            logger.error(f"Error loading translation mapping: {e}")
            return False
    
    def discover_tmdl_files(self) -> List[TMDLFile]:
        """
        Discover all .tmdl files in the tables directory
        
        Returns:
            List[TMDLFile]: List of discovered TMDL files
        """
        self.tmdl_files.clear()
        
        if not self.tables_path or not self.tables_path.exists():
            logger.error("Tables path not found")
            return []
        
        for tmdl_file in self.tables_path.glob("*.tmdl"):
            table_name = tmdl_file.stem
            
            try:
                with open(tmdl_file, 'r', encoding='utf-8') as f:
                    content = f.read()
                
                tmdl_obj = TMDLFile(
                    file_path=tmdl_file,
                    table_name=table_name,
                    content=content
                )
                
                tmdl_obj.parsed_data = self._parse_tmdl_content(content)
                self.tmdl_files.append(tmdl_obj)
                
                logger.info(f"Discovered TMDL file: {table_name}")
                
            except Exception as e:
                logger.error(f"Error reading {tmdl_file}: {e}")
        
        logger.info(f"Total TMDL files discovered: {len(self.tmdl_files)}")
        return self.tmdl_files
    
    def _parse_tmdl_content(self, content: str) -> Dict[str, Any]:
        """Parse TMDL content to extract structured information"""
        parsed_data = {
            'tables': [],
            'measures': [],
            'columns': [],
            'relationships': [],
            'annotations': [],
            'raw_sections': {}
        }
        
        try:
            sections = self._split_tmdl_sections(content)
            parsed_data['raw_sections'] = sections
            parsed_data['tables'] = self._extract_tables(content)
            parsed_data['measures'] = self._extract_measures(content)
            parsed_data['columns'] = self._extract_columns(content)
            parsed_data['relationships'] = self._extract_relationships(content)
            parsed_data['annotations'] = self._extract_annotations(content)
        except Exception as e:
            logger.warning(f"Error parsing TMDL content: {e}")
        
        return parsed_data
    
    def _split_tmdl_sections(self, content: str) -> Dict[str, str]:
        """Split TMDL content into logical sections"""
        sections = {}
        current_section = None
        current_content = []
        
        for line in content.split('\n'):
            if line.strip().startswith('table ') or line.strip().startswith('measure '):
                if current_section:
                    sections[current_section] = '\n'.join(current_content)
                current_section = line.strip()
                current_content = [line]
            else:
                if current_section:
                    current_content.append(line)
                else:
                    if 'header' not in sections:
                        sections['header'] = ''
                    sections['header'] += line + '\n'
        
        if current_section and current_content:
            sections[current_section] = '\n'.join(current_content)
        
        return sections
    
    def _extract_tables(self, content: str) -> List[Dict[str, Any]]:
        """Extract table definitions from TMDL content"""
        tables = []
        table_pattern = r'table\s+([\'"]?)(\w+)\1\s*\{'
        
        for match in re.finditer(table_pattern, content):
            table_name = match.group(2)
            tables.append({'name': table_name, 'definition_start': match.start()})
        
        return tables
    
    def _extract_measures(self, content: str) -> List[Dict[str, Any]]:
        """Extract measure definitions from TMDL content"""
        measures = []
        measure_pattern = r'''measure\s+                  
                            (?:['"]?)                    
                            ([^'"\s][^'"\n]*?)          
                            (?:['"]?)                    
                            \s*=\s*                      
                            (.*?)                        
                            (?=\s*(?:measure\s|$|\}))   '''
        
        for match in re.finditer(measure_pattern, content, re.DOTALL | re.VERBOSE):
            measure_name = match.group(1)
            dax_expression = match.group(2).strip()
            
            dax_expression = re.sub(r'\s+', ' ', dax_expression)
            dax_expression = re.sub(r'`{3,}', '', dax_expression)
            dax_expression = dax_expression.strip()
            
            measures.append({
                'name': measure_name,
                'dax': dax_expression,
                'position': match.start()
            })
            logger.debug(f"Found measure: {measure_name}")
        
        return measures
    
    def _extract_columns(self, content: str) -> List[Dict[str, Any]]:
        """Extract column definitions from TMDL content"""
        columns = []
        column_pattern = r'column\s+([\'"]?)(\w+)\1'
        
        for match in re.finditer(column_pattern, content):
            column_name = match.group(2)
            columns.append({'name': column_name, 'position': match.start()})
        
        return columns
    
    def _extract_relationships(self, content: str) -> List[Dict[str, Any]]:
        """Extract relationship definitions from TMDL content"""
        relationships = []
        relationship_pattern = r'relationship\s+.*?(?=\n\s*(?:relationship|table|measure|\}|\Z))'
        
        for match in re.finditer(relationship_pattern, content, re.DOTALL):
            relationships.append({
                'definition': match.group(0).strip(),
                'position': match.start()
            })
        
        return relationships
    
    def _extract_annotations(self, content: str) -> List[Dict[str, Any]]:
        """Extract annotation definitions from TMDL content"""
        annotations = []
        annotation_pattern = r'annotation\s+([\'"]?)(\w+)\1\s*=\s*([\'"]?)(.*?)\3'
        
        for match in re.finditer(annotation_pattern, content):
            annotations.append({
                'name': match.group(2),
                'value': match.group(4),
                'position': match.start()
            })
        
        return annotations
    
    def translate_measures_in_tmdl(self, tmdl_file: TMDLFile) -> bool:
        """
        Translate measure names in a TMDL file using the loaded translation mapping
        
        Args:
            tmdl_file (TMDLFile): The TMDL file to process
            
        Returns:
            bool: True if any translations were applied
        """
        if not self.translation_mapping:
            logger.warning("No translation mapping loaded")
            return False
        
        original_content = tmdl_file.content
        content = tmdl_file.content
        translations_applied = 0
        
        # Find all measures in the file
        measures = tmdl_file.parsed_data.get('measures', [])
        
        for measure in measures:
            measure_name = measure['name']
            
            # Check if this measure needs translation
            if measure_name in self.translation_mapping:
                translated_name = self.translation_mapping[measure_name]
                
                # Helper function to check if name needs quotes
                def needs_quotes(name):
                    # If name contains spaces, special characters, or non-ASCII characters, it needs quotes
                    return bool(re.search(r'[\s\-\u0900-\u097F\u4e00-\u9fff]', name))
                
                # Format the translated name with quotes if needed
                formatted_translated_name = f"'{translated_name}'" if needs_quotes(translated_name) else translated_name
                
                # Create patterns to replace measure definition
                # Handle both quoted and unquoted original names
                patterns_to_try = [
                    # Original name with quotes
                    (rf"(measure\s+['\"]){re.escape(measure_name)}(['\"]?\s*=)", 
                    rf"\g<1>{translated_name}\g<2>"),
                    # Original name without quotes
                    (rf"(measure\s+){re.escape(measure_name)}(\s*=)", 
                    rf"\g<1>{formatted_translated_name}\g<2>"),
                ]
                
                for pattern, replacement in patterns_to_try:
                    new_content = re.sub(pattern, replacement, content)
                    if new_content != content:
                        content = new_content
                        translations_applied += 1
                        self.applied_translations.append((measure_name, translated_name))
                        logger.info(f"Translated measure: '{measure_name}' -> '{translated_name}' in {tmdl_file.table_name}")
                        break
                
                # Also update references to this measure in DAX expressions
                dax_ref_patterns = [
                    (rf'\[{re.escape(measure_name)}\]', f'[{translated_name}]'),
                    (rf'"{re.escape(measure_name)}"', f'"{translated_name}"'),
                    (rf"'{re.escape(measure_name)}'", f"'{translated_name}'"),
                ]
                
                for old_pattern, new_pattern in dax_ref_patterns:
                    if re.search(old_pattern, content):
                        content = re.sub(old_pattern, new_pattern, content)
                        logger.info(f"Updated DAX reference: {old_pattern} -> {new_pattern}")
        
        # Update the file content if translations were applied
        if content != original_content:
            tmdl_file.content = content
            tmdl_file.is_modified = True
            # Re-parse the modified content
            tmdl_file.parsed_data = self._parse_tmdl_content(content)
            
        logger.info(f"Applied {translations_applied} translations in {tmdl_file.table_name}")
        return translations_applied > 0

    def translate_all_measures(self) -> Dict[str, int]:
        """
        Apply translations to all TMDL files
        
        Returns:
            Dict[str, int]: Summary of translations per table
        """
        if not self.translation_mapping:
            logger.error("No translation mapping loaded. Call load_translation_mapping() first.")
            return {}
        
        translation_summary = {}
        self.applied_translations.clear()
        
        for tmdl_file in self.tmdl_files:
            translations_applied = self.translate_measures_in_tmdl(tmdl_file)
            if translations_applied:
                translation_summary[tmdl_file.table_name] = len([t for t in self.applied_translations])
        
        logger.info(f"Translation complete. Total files modified: {len(translation_summary)}")
        return translation_summary
    
    def _update_report_json_translations(self):
        """Update translated measure references in report.json"""
        if not self.report_file or not self.applied_translations:
            logger.warning("No report file or translations to process")
            return
        
        logger.info(f"Starting report.json translation update with {len(self.applied_translations)} translations")
        total_updates = 0
        
        def update_json_recursively(obj, path=""):
            """Recursively update JSON object with translations"""
            nonlocal total_updates
            
            if isinstance(obj, dict):
                for key, value in obj.items():
                    current_path = f"{path}.{key}" if path else key
                    
                    if isinstance(value, str):
                        original_value = value
                        updated_value = self._apply_translation_to_string(value)
                        if updated_value != original_value:
                            obj[key] = updated_value
                            total_updates += 1
                            logger.info(f"Updated field at {current_path}")
                    
                    elif isinstance(value, (dict, list)):
                        update_json_recursively(value, current_path)
            
            elif isinstance(obj, list):
                for i, item in enumerate(obj):
                    if isinstance(item, (dict, list)):
                        update_json_recursively(item, f"{path}[{i}]")
                    elif isinstance(item, str):
                        original_item = item
                        updated_item = self._apply_translation_to_string(item)
                        if updated_item != original_item:
                            obj[i] = updated_item
                            total_updates += 1
                            logger.info(f"Updated list item at {path}[{i}]")

        try:
            update_json_recursively(self.report_file.content)
            
            if total_updates > 0:
                self.report_file.is_modified = True
                logger.info(f"Successfully updated {total_updates} measure references in report.json")
            else:
                logger.warning("No measure references found to update in report.json")
                
        except Exception as e:
            logger.error(f"Error updating report.json: {e}")
    
    def _apply_translation_to_string(self, text: str) -> str:
        """Apply translations to any string (including JSON strings)"""
        updated_text = text
        
        for old_name, new_name in self.applied_translations:
            old_escaped = re.escape(old_name)
            
            # Comprehensive patterns for all Power BI references
            patterns = [
                (f'"Property":"{old_name}"', f'"Property":"{new_name}"'),
                (f'"NativeReferenceName":"{old_name}"', f'"NativeReferenceName":"{new_name}"'),
                (f"'{old_name}", f"'{new_name}"),
                (f'"{old_name}', f'"{new_name}'),
                (rf'("{old_escaped}")', f'"{new_name}"'),
                (rf"('{old_escaped}')", f"'{new_name}'"),
            ]
            
            for old_pattern, new_pattern in patterns:
                if old_pattern in updated_text:
                    count_before = updated_text.count(old_pattern)
                    updated_text = updated_text.replace(old_pattern, new_pattern)
                    if count_before > 0:
                        logger.debug(f"Applied translation pattern '{old_pattern}' -> '{new_pattern}' ({count_before} times)")
            
            # Handle visual titles and text with spaces
            title_patterns = [
                (f"'{old_name} by", f"'{new_name} by"),
                (f'"{old_name} by', f'"{new_name} by'),
                (f'{old_name} by', f'{new_name} by'),
            ]
            
            for old_pattern, new_pattern in title_patterns:
                if old_pattern in updated_text:
                    count_before = updated_text.count(old_pattern)
                    updated_text = updated_text.replace(old_pattern, new_pattern)
                    if count_before > 0:
                        logger.debug(f"Applied title pattern '{old_pattern}' -> '{new_pattern}' ({count_before} times)")
        
        return updated_text
    
    def create_backup(self):
        """Create backup of all TMDL files and report.json before modifications"""
        if not self.backup_dir.exists():
            self.backup_dir.mkdir(parents=True)
        
        from datetime import datetime
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        backup_folder = self.backup_dir / f"backup_{timestamp}"
        backup_folder.mkdir()
        
        tmdl_backup_count = 0
        for tmdl_file in self.tmdl_files:
            backup_file = backup_folder / tmdl_file.file_path.name
            backup_file.write_text(tmdl_file.content, encoding='utf-8')
            tmdl_backup_count += 1
        
        if self.report_file:
            backup_report = backup_folder / "report.json"
            with open(backup_report, 'w', encoding='utf-8') as f:
                json.dump(self.report_file.content, f, indent=2, ensure_ascii=False)
        
        logger.info(f"Backup created at: {backup_folder}")
        logger.info(f"Backed up {tmdl_backup_count} TMDL files and report.json")
        return backup_folder
    
    def save_changes(self, create_backup: bool = True):
        """Save all modified TMDL files and report.json"""
        if create_backup:
            self.create_backup()
        
        modified_count = 0
        
        for tmdl_file in self.tmdl_files:
            if tmdl_file.is_modified:
                try:
                    with open(tmdl_file.file_path, 'w', encoding='utf-8') as f:
                        f.write(tmdl_file.content)
                    modified_count += 1
                    logger.info(f"Saved changes to TMDL: {tmdl_file.table_name}")
                except Exception as e:
                    logger.error(f"Error saving {tmdl_file.table_name}: {e}")
        
        if self.report_file and self.report_file.is_modified:
            try:
                with open(self.report_file.file_path, 'w', encoding='utf-8') as f:
                    json.dump(self.report_file.content, f, indent=2, ensure_ascii=False)
                modified_count += 1
                logger.info("Saved changes to: report.json")
            except Exception as e:
                logger.error(f"Error saving report.json: {e}")
        
        logger.info(f"Total files saved: {modified_count}")
    
    def list_all_measures(self) -> Dict[str, List[str]]:
        """Get all measures organized by table"""
        all_measures = {}
        for tmdl_file in self.tmdl_files:
            measures = [m['name'] for m in tmdl_file.parsed_data.get('measures', [])]
            if measures:
                all_measures[tmdl_file.table_name] = measures
        return all_measures
    
    def preview_translations(self) -> Dict[str, List[str]]:
        """Preview what translations will be applied without making changes"""
        if not self.translation_mapping:
            return {"error": ["No translation mapping loaded"]}
        
        preview = {}
        all_measures = self.list_all_measures()
        
        for table_name, measures in all_measures.items():
            translations_for_table = []
            for measure in measures:
                if measure in self.translation_mapping:
                    translations_for_table.append(f"{measure} -> {self.translation_mapping[measure]}")
            
            if translations_for_table:
                preview[table_name] = translations_for_table
        
        return preview
    
    def get_translation_summary(self) -> Dict[str, Any]:
        """Get summary of translation mapping and potential matches"""
        if not self.translation_mapping:
            return {"error": "No translation mapping loaded"}
        
        all_measures = self.list_all_measures()
        flat_measures = [measure for measures in all_measures.values() for measure in measures]
        
        summary = {
            "total_translations_available": len(self.translation_mapping),
            "total_measures_in_model": len(flat_measures),
            "matches_found": 0,
            "measures_to_translate": [],
            "unmatched_measures": [],
            "unused_translations": []
        }
        
        for measure in flat_measures:
            if measure in self.translation_mapping:
                summary["matches_found"] += 1
                summary["measures_to_translate"].append(f"{measure} -> {self.translation_mapping[measure]}")
            else:
                summary["unmatched_measures"].append(measure)
        
        used_translations = set(measure for measures in all_measures.values() for measure in measures if measure in self.translation_mapping)
        summary["unused_translations"] = [trans for trans in self.translation_mapping.keys() if trans not in used_translations]
        
        return summary


def main():
    """Main function for translating measures in PBIP files"""
    print("\n" + "="*60)
    print("PBIP MEASURE TRANSLATION TOOL")
    print("="*60)
    
    # Get PBIP path
    pbip_path = input("Enter the path to your PBIP folder: ").strip()
    if not pbip_path:
        print("Path cannot be empty!")
        return
        
    # Get translation file path
    translation_path = input("Enter the path to your translation JSON file: ").strip()
    if not translation_path:
        print("Translation file path cannot be empty!")
        return
        
    try:
        # Initialize editor
        editor = PBIPTranslationEditor(pbip_path)
        editor.discover_tmdl_files()
        
        # Load translation mapping
        if not editor.load_translation_mapping(translation_path):
            print("Failed to load translation mapping!")
            return
        
        # Show current measures
        print("\nAvailable measures in your PBIP:")
        all_measures = editor.list_all_measures()
        for table, measures in all_measures.items():
            print(f"\nTable: {table}")
            for measure in measures:
                print(f"  - {measure}")
        
        # Show translation preview
        print("\n" + "="*60)
        print("TRANSLATION PREVIEW")
        print("="*60)
        
        preview = editor.preview_translations()
        if not preview or "error" in preview:
            print("No translations to apply or error occurred")
            return
        
        total_translations = 0
        for table, translations in preview.items():
            print(f"\nTable: {table}")
            for translation in translations:
                print(f"  {translation}")
                total_translations += 1
        
        if total_translations == 0:
            print("No matching measures found for translation")
            return
        
        # Show summary
        summary = editor.get_translation_summary()
        print(f"\nSummary:")
        print(f"  - Total translations available: {summary['total_translations_available']}")
        print(f"  - Total measures in model: {summary['total_measures_in_model']}")
        print(f"  - Matches found: {summary['matches_found']}")
        print(f"  - Unmatched measures: {len(summary['unmatched_measures'])}")
        print(f"  - Unused translations: {len(summary['unused_translations'])}")
        
        # Confirm translation
        confirm = input(f"\nProceed with translating {total_translations} measures? (y/n): ").lower()
        if confirm != 'y':
            print("\nOperation cancelled!")
            return
        
        # Apply translations
        print("\nApplying translations...")
        translation_summary = editor.translate_all_measures()
        
        # Update report.json
        print("Updating report.json...")
        editor._update_report_json_translations()
        
        # Save changes
        print("Saving changes...")
        editor.save_changes()
        
        print(f"\nTranslation completed successfully!")
        print(f"Files modified: {len(translation_summary)}")
        print(f"Backup created in: {editor.backup_dir}")
        
        # Show what was translated
        print("\nTranslations applied:")
        for old_name, new_name in editor.applied_translations:
            print(f"  {old_name} -> {new_name}")
            
        print("\nNEXT STEPS:")
        print("1. Open your .pbip file in Power BI Desktop")
        print("2. Verify that all visuals display the translated measure names")
        print("3. Check that all calculations are working correctly")
        
    except Exception as e:
        print(f"\nError during translation: {e}")
        import traceback
        traceback.print_exc()


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\nOperation cancelled by user.")
    except Exception as e:
        print(f"\nAn error occurred: {e}")
    finally:
        print("\nExiting...")