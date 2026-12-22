import json
import os
import re

class GlossaryAuditBot:
    def __init__(self, target_language="PTBR", hub_dir=None, log_lock=None):
        self.target_language = target_language
        self.hub_dir = hub_dir or os.getcwd()
        self.app_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        self.log_lock = log_lock
        self.log_filepath = os.path.join(self.app_dir, "bots", "translation_log.txt")
            
        self.glossary = self._load_glossary()

    def _log(self, message: str):
        import datetime
        timestamp = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        if self.log_lock:
            with self.log_lock:
                with open(self.log_filepath, "a", encoding="utf-8") as f:
                    f.write(f"[{timestamp}] {message}\n")
        else:
            with open(self.log_filepath, "a", encoding="utf-8") as f:
                f.write(f"[{timestamp}] {message}\n")

    def _load_glossary(self) -> dict:
        self.glossary_path = os.path.join(self.hub_dir, "Glossary", "glossary.json")
        filepath = self.glossary_path

        if not os.path.exists(filepath):
            msg = f"[AuditorBot] Warning: Glossary file {filepath} not found."
            print(msg)
            self._log(msg)
            return {}

        with open(filepath, "r", encoding="utf-8") as f:
            raw_data = json.load(f)
            
        filtered_glossary = {}
        for eng_term, translations in raw_data.items():
            if not isinstance(translations, dict):
                continue
            target = translations.get(self.target_language)
            if isinstance(target, str) and target.strip():
                value = target.strip()
                raw_context = translations.get("context")
                context = raw_context.strip() if isinstance(raw_context, str) else ""
                if context:
                    value = f"{value} (context: {context})"
                filtered_glossary[eng_term] = value
                
        return filtered_glossary

    def get_relevant_terms(self, original_content: str) -> dict:
        """
        Scans the original English content and returns a subset of the glossary
        containing only the terms that appear in the text.
        """
        if not self.glossary:
            return {}
            
        relevant_terms = {}
        content_lower = original_content.lower()
        
        for eng_term, trans_term in self.glossary.items():
            # A simple substring check works well for English terms in our glossary
            if eng_term.lower() in content_lower:
                relevant_terms[eng_term] = trans_term
                
        if relevant_terms:
            msg = f"[AuditorBot] Found {len(relevant_terms)} relevant glossary terms in text."
            self._log(msg)
                
        return relevant_terms
