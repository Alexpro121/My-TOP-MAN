import os
import json
import requests
from groq import Groq
from typing import Dict, Optional, Any, List
import logging
from bs4 import BeautifulSoup
from urllib.parse import urlparse

logger = logging.getLogger(__name__)

class SearchAgent:
    def __init__(self):
        self.api_key = os.environ.get("GROQ_API_KEY")
        if not self.api_key:
            raise ValueError("GROQ_API_KEY не знайдено")
        
        self.client = Groq(api_key=self.api_key)
        self.model = "llama-3.3-70b-versatile"
        self.compound_model = "groq/compound-mini"
        
        self.max_urls_to_parse = 3
        self.max_text_length = 5000
    
    def scrape_webpage(self, url: str) -> Dict[str, str]:
        try:
            logger.info(f"🌐 Парсимо: {url}")
            
            if url.lower().endswith('.pdf'):
                return {"url": url, "success": False, "error": "PDF не підтримується"}
            
            headers = {'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36'}
            resp = requests.get(url, timeout=10, headers=headers)
            resp.raise_for_status()
            
            ct = resp.headers.get('Content-Type', '').lower()
            if 'pdf' in ct:
                return {"url": url, "success": False, "error": "PDF не підтримується"}
            
            soup = BeautifulSoup(resp.content, 'html.parser')
            
            for tag in soup(['script', 'style', 'nav', 'header', 'footer', 'aside']):
                tag.decompose()
            
            title = soup.title.string if soup.title else ""
            
            main = soup.find('main') or soup.find('article') or soup.find('div', class_='content')
            
            if main:
                text = main.get_text(separator=' ', strip=True)
            else:
                text = soup.get_text(separator=' ', strip=True)
            
            text = ' '.join(text.split())
            
            if len(text) > self.max_text_length:
                text = text[:self.max_text_length] + "..."
            
            logger.info(f"✅ Спарсено {len(text)} chars")
            return {"url": url, "title": title, "text": text, "success": True}
            
        except requests.Timeout:
            return {"url": url, "success": False, "error": "Timeout"}
        except requests.RequestException as e:
            return {"url": url, "success": False, "error": str(e)}
        except Exception as e:
            logger.error(f"❌ Помилка: {e}")
            return {"url": url, "success": False, "error": str(e)}
    
    def extract_urls_from_search_results(self, search_results: List) -> List[str]:
        urls = []
        
        for result in search_results:
            if hasattr(result, 'url') and result.url:
                urls.append(result.url)
            elif isinstance(result, dict) and 'url' in result:
                urls.append(result['url'])
        
        return urls[:self.max_urls_to_parse]
        
    def search_with_compound(self, query: str, parse_websites: bool = True) -> Dict[str, Any]:
        """
        Пошук з використанням Compound System (вбудований веб-пошук)
        Це найпростіший спосіб з автоматичним веб-пошуком
        
        Args:
            query: Пошуковий запит
            parse_websites: Чи парсити повний текст з знайдених сайтів
        """
        try:
            logger.info(f"🔍 Спроба пошуку через Compound ({self.compound_model})...")
            
            response = self.client.chat.completions.create(
                model=self.compound_model,
                messages=[
                    {
                        "role": "system",
                        "content": "Ти пошуковий асистент. Знаходь АКТУАЛЬНУ інформацію в ІНТЕРНЕТІ та надавай точні відповіді з посиланнями на джерела. ОБОВ'ЯЗКОВО використовуй веб-пошук для всіх запитів."
                    },
                    {
                        "role": "user",
                        "content": query
                    }
                ],
                temperature=0.3,
                max_tokens=1000
            )
            
            answer = response.choices[0].message.content
            
            # Перевіряємо чи були використані інструменти
            tools_used = []
            search_results = []
            
            if hasattr(response.choices[0].message, 'executed_tools'):
                tools_used = response.choices[0].message.executed_tools or []
                
                # Витягуємо search_results якщо є
                for tool in tools_used:
                    if hasattr(tool, 'search_results') and tool.search_results:
                        if hasattr(tool.search_results, 'results'):
                            search_results = tool.search_results.results
            
            logger.info(f"✅ Compound відповів. Tools used: {tools_used if tools_used else 'НЕМАЄ (можливо не використав веб-пошук!)'}")
            
            # Якщо tools не використані - це означає модель відповіла зі своїх знань
            if not tools_used:
                logger.warning(f"⚠️ Compound НЕ використав веб-пошук! Відповідь зі знань моделі.")
            
            # Парсимо сайти якщо потрібно
            parsed_content = []
            if parse_websites and search_results:
                logger.info(f"📄 Знайдено {len(search_results)} результатів, парсимо топ-{self.max_urls_to_parse}...")
                
                urls = self.extract_urls_from_search_results(search_results)
                
                for url in urls:
                    scraped = self.scrape_webpage(url)
                    if scraped.get('success'):
                        parsed_content.append(scraped)
                
                logger.info(f"✅ Успішно спарсено {len(parsed_content)} сайтів")
                
                # Якщо є спарсений контент, додаємо його до аналізу
                if parsed_content:
                    # Формуємо розширений контекст
                    enhanced_context = f"Початкова відповідь: {answer}\n\n"
                    enhanced_context += "ПОВНИЙ ТЕКСТ З САЙТІВ:\n\n"
                    
                    for i, content in enumerate(parsed_content, 1):
                        enhanced_context += f"--- Сайт {i}: {content['title']} ---\n"
                        enhanced_context += f"URL: {content['url']}\n"
                        enhanced_context += f"{content['text']}\n\n"
                    
                    # Переаналізуємо з повним контекстом
                    logger.info("🔄 Переаналізуємо запит з повним текстом сайтів...")
                    
                    reanalysis = self.client.chat.completions.create(
                        model=self.model,
                        messages=[
                            {
                                "role": "system",
                                "content": "Ти аналітик, який читає повний текст сайтів та надає детальні відповіді на основі РЕАЛЬНОГО вмісту сторінок."
                            },
                            {
                                "role": "user",
                                "content": f"Запит користувача: {query}\n\n{enhanced_context}\n\nНа основі ПОВНОГО тексту з сайтів, дай детальну та точну відповідь."
                            }
                        ],
                        temperature=0.4,
                        max_tokens=2000
                    )
                    
                    answer = reanalysis.choices[0].message.content
                    logger.info("✅ Отримано покращену відповідь на основі повного тексту")
            
            return {
                "success": True,
                "query": query,
                "answer": answer,
                "tools_used": tools_used,
                "model": self.compound_model,
                "web_search_used": bool(tools_used),
                "parsed_websites": len(parsed_content),
                "parsed_content": parsed_content
            }
            
        except Exception as e:
            logger.error(f"❌ Помилка при пошуку через Compound: {e}")
            logger.info(f"🔄 Fallback на Llama модель...")
            # Fallback на звичайну модель
            return self.search_with_llama(query)
    
    def search_with_llama(self, query: str) -> Dict[str, Any]:
        """
        Пошук з використанням llama-3.3-70b-versatile
        (без веб-пошуку, використовує знання моделі)
        """
        try:
            response = self.client.chat.completions.create(
                model=self.model,
                messages=[
                    {
                        "role": "system",
                        "content": "Ти корисний асистент, який надає точні та актуальні відповіді на запитання користувачів."
                    },
                    {
                        "role": "user",
                        "content": query
                    }
                ],
                temperature=0.4,
                max_tokens=1000
            )
            
            answer = response.choices[0].message.content
            
            return {
                "success": True,
                "query": query,
                "answer": answer,
                "tools_used": [],
                "model": self.model,
                "note": "Відповідь базується на знаннях моделі (без веб-пошуку)"
            }
            
        except Exception as e:
            logger.error(f"Помилка при пошуку через Llama: {e}")
            return {
                "success": False,
                "query": query,
                "error": str(e),
                "answer": f"⚠️ Виникла помилка при обробці запиту: {e}"
            }
    
    def search_song(self, query: str) -> Dict[str, Any]:
        """
        Спеціалізований пошук пісень та музичної інформації
        
        Args:
            query: Назва пісні, виконавець або текст пісні
            
        Returns:
            Словник з інформацією про пісню
        """
        try:
            logger.info(f"🎵 Пошук пісні: {query}")
            
            # Оптимізуємо запит для пошуку пісень
            optimized_query = f"{query} текст пісні lyrics"
            
            response = self.client.chat.completions.create(
                model=self.compound_model,
                messages=[
                    {
                        "role": "system",
                        "content": "Ти музичний експерт. Знаходь інформацію про пісні: текст, виконавець, рік випуску, цікаві факти. ОБОВ'ЯЗКОВО використовуй веб-пошук для актуальної інформації про музику."
                    },
                    {
                        "role": "user",
                        "content": optimized_query
                    }
                ],
                temperature=0.3,
                max_tokens=1500
            )
            
            answer = response.choices[0].message.content
            tools_used = []
            
            if hasattr(response.choices[0].message, 'executed_tools'):
                tools_used = response.choices[0].message.executed_tools or []
            
            logger.info(f"✅ Знайдено інформацію про пісню")
            
            return {
                "success": True,
                "query": query,
                "answer": answer,
                "type": "song",
                "model": self.compound_model,
                "web_search_used": bool(tools_used)
            }
            
        except Exception as e:
            logger.error(f"❌ Помилка пошуку пісні: {e}")
            return {
                "success": False,
                "query": query,
                "error": str(e),
                "answer": f"⚠️ Не вдалося знайти інформацію про пісню: {e}"
            }
    
    def search_person_facts(self, person_name: str) -> Dict[str, Any]:
        """
        Пошук фактів про конкретну людину
        
        Args:
            person_name: Ім'я та прізвище людини
            
        Returns:
            Словник з фактами про людину
        """
        try:
            logger.info(f"👤 Пошук фактів про: {person_name}")
            
            response = self.client.chat.completions.create(
                model=self.compound_model,
                messages=[
                    {
                        "role": "system",
                        "content": "Ти дослідник, який знаходить АКТУАЛЬНІ факти про людей: біографія, досягнення, цікаві факти. ОБОВ'ЯЗКОВО використовуй веб-пошук для перевірки інформації."
                    },
                    {
                        "role": "user",
                        "content": f"Хто такий/така {person_name}? Розкажи основні факти, досягнення та цікаву інформацію."
                    }
                ],
                temperature=0.3,
                max_tokens=1500
            )
            
            answer = response.choices[0].message.content
            tools_used = []
            
            if hasattr(response.choices[0].message, 'executed_tools'):
                tools_used = response.choices[0].message.executed_tools or []
            
            logger.info(f"✅ Знайдено факти про {person_name}")
            
            return {
                "success": True,
                "query": person_name,
                "answer": answer,
                "type": "person_facts",
                "model": self.compound_model,
                "web_search_used": bool(tools_used)
            }
            
        except Exception as e:
            logger.error(f"❌ Помилка пошуку фактів: {e}")
            return {
                "success": False,
                "query": person_name,
                "error": str(e),
                "answer": f"⚠️ Не вдалося знайти факти: {e}"
            }
    
    def search_topic_facts(self, topic: str) -> Dict[str, Any]:
        """
        Пошук фактів про будь-яку тему
        
        Args:
            topic: Тема для пошуку
            
        Returns:
            Словник з фактами про тему
        """
        try:
            logger.info(f"📚 Пошук фактів про тему: {topic}")
            
            response = self.client.chat.completions.create(
                model=self.compound_model,
                messages=[
                    {
                        "role": "system",
                        "content": "Ти експерт-енциклопедист. Знаходь АКТУАЛЬНІ та цікаві факти про будь-які теми. ОБОВ'ЯЗКОВО використовуй веб-пошук."
                    },
                    {
                        "role": "user",
                        "content": f"Розкажи цікаві та важливі факти про: {topic}"
                    }
                ],
                temperature=0.3,
                max_tokens=1500
            )
            
            answer = response.choices[0].message.content
            tools_used = []
            
            if hasattr(response.choices[0].message, 'executed_tools'):
                tools_used = response.choices[0].message.executed_tools or []
            
            logger.info(f"✅ Знайдено факти про тему")
            
            return {
                "success": True,
                "query": topic,
                "answer": answer,
                "type": "topic_facts",
                "model": self.compound_model,
                "web_search_used": bool(tools_used)
            }
            
        except Exception as e:
            logger.error(f"❌ Помилка пошуку фактів про тему: {e}")
            return {
                "success": False,
                "query": topic,
                "error": str(e),
                "answer": f"⚠️ Не вдалося знайти факти: {e}"
            }

    def search(self, query: str, use_web_search: bool = True, parse_websites: bool = True) -> Dict[str, Any]:
        """
        Головна функція пошуку з автоматичним визначенням типу
        
        Args:
            query: Пошуковий запит користувача
            use_web_search: Чи використовувати веб-пошук (compound) або лише модель
            parse_websites: Чи парсити повний текст з знайдених сайтів
        
        Returns:
            Словник з результатами пошуку
        """
        logger.info(f"Пошуковий запит: {query}")
        
        # Визначаємо тип запиту
        query_lower = query.lower()
        
        # Перевіряємо чи це пошук пісні
        song_keywords = ['пісня', 'song', 'текст пісні', 'lyrics', 'музика', 'виконавець', 'співає']
        if any(keyword in query_lower for keyword in song_keywords):
            return self.search_song(query)
        
        # Перевіряємо чи це пошук фактів про людину (ім'я та прізвище)
        person_keywords = ['хто такий', 'хто така', 'who is', 'розкажи про']
        if any(keyword in query_lower for keyword in person_keywords):
            # Витягуємо ім'я з запиту
            for keyword in person_keywords:
                if keyword in query_lower:
                    name = query_lower.split(keyword)[-1].strip().strip('?').strip()
                    if name:
                        return self.search_person_facts(name)
        
        # Перевіряємо чи це пошук фактів про тему
        facts_keywords = ['факти про', 'цікаво про', 'facts about', 'розкажи про', 'що відомо про']
        if any(keyword in query_lower for keyword in facts_keywords):
            return self.search_topic_facts(query)
        
        # Стандартний пошук
        if use_web_search:
            return self.search_with_compound(query, parse_websites=parse_websites)
        else:
            return self.search_with_llama(query)
    
    def generate_search_query(self, user_question: str) -> str:
        """
        Генерує оптимізований пошуковий запит з питання користувача
        """
        try:
            prompt = f"""Створи короткий і точний пошуковий запит (3-10 слів) для знаходження відповіді на питання:

"{user_question}"

Тільки сам запит, без коментарів та пояснень."""

            response = self.client.chat.completions.create(
                model=self.model,
                messages=[{"role": "user", "content": prompt}],
                temperature=0.2,
                max_tokens=100
            )
            
            content = response.choices[0].message.content
            return content.strip() if content else user_question
            
        except Exception as e:
            logger.error(f"Помилка генерації запиту: {e}")
            # Повертаємо оригінальне питання якщо є помилка
            return user_question


# Допоміжна функція для простого використання
def quick_search(query: str, use_web_search: bool = True) -> str:
    """
    Швидкий пошук - повертає тільки текст відповіді
    
    Args:
        query: Пошуковий запит
        use_web_search: Використовувати веб-пошук
    
    Returns:
        Текст відповіді
    """
    agent = SearchAgent()
    result = agent.search(query, use_web_search)
    return result.get("answer", "Не вдалося знайти відповідь")


# Тестування (якщо запускати як окремий скрипт)
if __name__ == "__main__":
    import sys
    
    logging.basicConfig(level=logging.INFO)
    
    if len(sys.argv) > 1:
        query = " ".join(sys.argv[1:])
    else:
        query = "Які останні новини в сфері штучного інтелекту?"
    
    print(f"🔍 Пошуковий запит: {query}\n")
    
    agent = SearchAgent()
    result = agent.search(query)
    
    print(f"✅ Результат:")
    print(f"📝 Відповідь: {result['answer']}")
    if result.get('tools_used'):
        print(f"🔧 Використані інструменти: {result['tools_used']}")
