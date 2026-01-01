#!/usr/bin/env python3
"""
Google Maps Business Scraper
Scrapes business information from Google Maps based on location and category.
"""

import asyncio
import csv
import json
import re
import sys
from datetime import datetime
from urllib.parse import urlparse

try:
    from playwright.async_api import async_playwright, TimeoutError as PlaywrightTimeout
except ImportError:
    print("Playwright not installed. Installing...")
    import subprocess
    subprocess.check_call([sys.executable, "-m", "pip", "install", "playwright"])
    subprocess.check_call([sys.executable, "-m", "playwright", "install", "chromium"])
    from playwright.async_api import async_playwright, TimeoutError as PlaywrightTimeout


class GoogleMapsScraper:
    """Scrape business data from Google Maps."""
    
    def __init__(self, headless: bool = True):
        self.headless = headless
        self.browser = None
        self.page = None
        self.results = []
        
    async def start_browser(self):
        """Start the browser instance."""
        self.playwright = await async_playwright().start()
        self.browser = await self.playwright.chromium.launch(
            headless=self.headless,
            args=['--no-sandbox', '--disable-dev-shm-usage']
        )
        self.context = await self.browser.new_context(
            viewport={'width': 1920, 'height': 1080},
            user_agent='Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36'
        )
        self.page = await self.context.new_page()
        
    async def close_browser(self):
        """Close the browser instance."""
        if self.browser:
            await self.browser.close()
        if self.playwright:
            await self.playwright.stop()
            
    async def search(self, location: str, category: str):
        """Search for businesses on Google Maps."""
        search_query = f"{category} in {location}"
        search_url = f"https://www.google.com/maps/search/{search_query.replace(' ', '+')}"
        
        print(f"\n🔍 Searching: {search_query}")
        print(f"📍 URL: {search_url}\n")
        
        await self.page.goto(search_url, wait_until='networkidle', timeout=60000)
        
        # Wait for results to load
        await asyncio.sleep(3)
        
        # Handle consent popup if it appears
        try:
            consent_button = await self.page.query_selector('button[aria-label*="Accept"]')
            if consent_button:
                await consent_button.click()
                await asyncio.sleep(2)
        except:
            pass
            
    async def scroll_results(self, max_results: int = 50):
        """Scroll through search results to load more businesses."""
        print(f"📜 Scrolling to load up to {max_results} results...")
        
        # Find the scrollable results container
        results_selector = 'div[role="feed"]'
        
        try:
            await self.page.wait_for_selector(results_selector, timeout=10000)
        except:
            print("⚠️  Could not find results container. Trying alternative approach...")
            return
            
        last_count = 0
        same_count_iterations = 0
        
        while True:
            # Scroll the results panel
            await self.page.evaluate('''
                const feed = document.querySelector('div[role="feed"]');
                if (feed) {
                    feed.scrollTop = feed.scrollHeight;
                }
            ''')
            
            await asyncio.sleep(2)
            
            # Count current results
            items = await self.page.query_selector_all('div[role="feed"] > div > div[jsaction]')
            current_count = len(items)
            
            print(f"   Found {current_count} businesses...", end='\r')
            
            if current_count >= max_results:
                print(f"\n✅ Reached target of {max_results} results")
                break
                
            if current_count == last_count:
                same_count_iterations += 1
                if same_count_iterations >= 3:
                    print(f"\n✅ Loaded all available results: {current_count}")
                    break
            else:
                same_count_iterations = 0
                
            last_count = current_count
            
        return current_count
        
    async def extract_business_links(self):
        """Extract all business listing links from search results."""
        links = await self.page.evaluate('''
            () => {
                const items = document.querySelectorAll('div[role="feed"] a[href*="/maps/place/"]');
                return Array.from(items).map(a => a.href);
            }
        ''')
        
        # Remove duplicates while preserving order
        seen = set()
        unique_links = []
        for link in links:
            if link not in seen:
                seen.add(link)
                unique_links.append(link)
                
        print(f"📋 Found {len(unique_links)} unique business links")
        return unique_links
        
    async def extract_business_details(self, url: str, index: int, total: int):
        """Extract detailed information from a business page."""
        print(f"   [{index}/{total}] Scraping business...", end='\r')
        
        business = {
            'Name': '',
            'Full Address': '',
            'Categories': '',
            'Phone': '',
            'Review Count': '',
            'Average Rating': '',
            'Review URL': '',
            'Google Maps URL': url,
            'Website': '',
            'Domain': '',
            'Opening Hours': '',
            'Google Knowledge URL': '',
            'Email': '',
            'Social Medias': '',
            'Facebook': '',
            'Instagram': '',
            'Twitter': '',
            'Yelp': ''
        }
        
        try:
            await self.page.goto(url, wait_until='networkidle', timeout=30000)
            await asyncio.sleep(2)
            
            # Extract business name
            try:
                name_element = await self.page.query_selector('h1')
                if name_element:
                    business['Name'] = await name_element.inner_text()
            except:
                pass
                
            # Extract rating
            try:
                rating_element = await self.page.query_selector('div[role="img"][aria-label*="stars"]')
                if rating_element:
                    aria_label = await rating_element.get_attribute('aria-label')
                    if aria_label:
                        rating_match = re.search(r'([\d.]+)\s*stars?', aria_label)
                        if rating_match:
                            business['Average Rating'] = rating_match.group(1)
            except:
                pass
                
            # Extract review count
            try:
                review_element = await self.page.query_selector('button[aria-label*="reviews"]')
                if review_element:
                    aria_label = await review_element.get_attribute('aria-label')
                    if aria_label:
                        count_match = re.search(r'([\d,]+)\s*reviews?', aria_label)
                        if count_match:
                            business['Review Count'] = count_match.group(1).replace(',', '')
                            
                    # Get review URL
                    business['Review URL'] = url + '/reviews'
            except:
                pass
                
            # Extract all info from the side panel
            info_buttons = await self.page.query_selector_all('button[data-item-id]')
            
            for button in info_buttons:
                try:
                    data_id = await button.get_attribute('data-item-id')
                    aria_label = await button.get_attribute('aria-label')
                    text = await button.inner_text()
                    
                    if not aria_label:
                        aria_label = text
                        
                    if data_id:
                        # Address
                        if 'address' in data_id.lower() or 'oloc' in data_id.lower():
                            business['Full Address'] = aria_label.replace('Address:', '').strip()
                            
                        # Phone
                        elif 'phone' in data_id.lower():
                            phone = aria_label.replace('Phone:', '').strip()
                            business['Phone'] = phone
                            
                        # Website
                        elif 'authority' in data_id.lower():
                            website = aria_label.replace('Website:', '').strip()
                            business['Website'] = website
                            if website:
                                try:
                                    parsed = urlparse(website if website.startswith('http') else f'https://{website}')
                                    business['Domain'] = parsed.netloc
                                except:
                                    pass
                                    
                except Exception as e:
                    continue
                    
            # Try to extract address from aria-label if not found
            if not business['Full Address']:
                try:
                    address_button = await self.page.query_selector('button[data-item-id*="address"], button[aria-label*="Address"]')
                    if address_button:
                        label = await address_button.get_attribute('aria-label')
                        if label:
                            business['Full Address'] = label.replace('Address:', '').strip()
                except:
                    pass
                    
            # Extract categories
            try:
                category_button = await self.page.query_selector('button[jsaction*="category"]')
                if category_button:
                    business['Categories'] = await category_button.inner_text()
            except:
                pass
                
            # Alternative category extraction
            if not business['Categories']:
                try:
                    # Categories are often in a button near the name
                    category_elements = await self.page.query_selector_all('button.DkEaL')
                    categories = []
                    for elem in category_elements:
                        cat_text = await elem.inner_text()
                        if cat_text and not cat_text.startswith('http'):
                            categories.append(cat_text)
                    business['Categories'] = ', '.join(categories)
                except:
                    pass
                    
            # Extract opening hours
            try:
                # Look for the hours section
                hours_button = await self.page.query_selector('button[data-item-id*="oh"], div[aria-label*="hours"]')
                if hours_button:
                    hours_label = await hours_button.get_attribute('aria-label')
                    if hours_label:
                        business['Opening Hours'] = hours_label
            except:
                pass
                
            # Alternative hours extraction
            if not business['Opening Hours']:
                try:
                    hours_elements = await self.page.query_selector_all('table[class*="eK4R0e"] tr')
                    hours_list = []
                    for row in hours_elements:
                        row_text = await row.inner_text()
                        if row_text:
                            hours_list.append(row_text.strip())
                    if hours_list:
                        business['Opening Hours'] = ' | '.join(hours_list)
                except:
                    pass
                    
            # Get page content for additional extraction
            page_content = await self.page.content()
            
            # Extract social media links
            social_patterns = {
                'Facebook': r'facebook\.com/[^\s"<>]+',
                'Instagram': r'instagram\.com/[^\s"<>]+',
                'Twitter': r'twitter\.com/[^\s"<>]+|x\.com/[^\s"<>]+',
                'Yelp': r'yelp\.com/biz/[^\s"<>]+'
            }
            
            social_medias = []
            for platform, pattern in social_patterns.items():
                matches = re.findall(pattern, page_content, re.IGNORECASE)
                if matches:
                    clean_url = f"https://{matches[0]}"
                    business[platform] = clean_url
                    social_medias.append(f"{platform}: {clean_url}")
                    
            business['Social Medias'] = ' | '.join(social_medias)
            
            # Extract email if present
            email_pattern = r'[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}'
            emails = re.findall(email_pattern, page_content)
            if emails:
                # Filter out common false positives
                valid_emails = [e for e in emails if not any(x in e.lower() for x in ['example', 'test', 'google', 'gstatic'])]
                if valid_emails:
                    business['Email'] = valid_emails[0]
                    
            # Google Knowledge URL
            business['Google Knowledge URL'] = url
            
        except PlaywrightTimeout:
            print(f"\n⚠️  Timeout while loading: {url[:50]}...")
        except Exception as e:
            print(f"\n⚠️  Error scraping business: {str(e)[:50]}")
            
        return business
        
    async def scrape(self, location: str, category: str, max_results: int = 50):
        """Main scraping method."""
        try:
            await self.start_browser()
            await self.search(location, category)
            await self.scroll_results(max_results)
            
            links = await self.extract_business_links()
            links = links[:max_results]  # Limit to max_results
            
            print(f"\n🏢 Extracting details from {len(links)} businesses...\n")
            
            for i, link in enumerate(links, 1):
                business = await self.extract_business_details(link, i, len(links))
                if business['Name']:  # Only add if we got the name
                    self.results.append(business)
                    print(f"   [{i}/{len(links)}] ✓ {business['Name'][:40]}...")
                    
            print(f"\n✅ Successfully scraped {len(self.results)} businesses!")
            
        finally:
            await self.close_browser()
            
        return self.results
        
    def save_to_csv(self, filename: str = None):
        """Save results to CSV file."""
        if not filename:
            timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
            filename = f"google_maps_results_{timestamp}.csv"
            
        if not self.results:
            print("⚠️  No results to save!")
            return
            
        fieldnames = [
            'Name', 'Full Address', 'Categories', 'Phone',
            'Review Count', 'Average Rating', 'Review URL',
            'Google Maps URL', 'Website', 'Domain',
            'Opening Hours', 'Google Knowledge URL',
            'Email', 'Social Medias', 'Facebook', 'Instagram', 'Twitter', 'Yelp'
        ]
        
        with open(filename, 'w', newline='', encoding='utf-8') as f:
            writer = csv.DictWriter(f, fieldnames=fieldnames)
            writer.writeheader()
            writer.writerows(self.results)
            
        print(f"💾 Saved to: {filename}")
        return filename
        
    def save_to_json(self, filename: str = None):
        """Save results to JSON file."""
        if not filename:
            timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
            filename = f"google_maps_results_{timestamp}.json"
            
        if not self.results:
            print("⚠️  No results to save!")
            return
            
        with open(filename, 'w', encoding='utf-8') as f:
            json.dump(self.results, f, indent=2, ensure_ascii=False)
            
        print(f"💾 Saved to: {filename}")
        return filename


async def main():
    """Main entry point."""
    print("\n" + "="*60)
    print("🗺️  GOOGLE MAPS BUSINESS SCRAPER")
    print("="*60)
    
    # Get user input
    if len(sys.argv) >= 3:
        location = sys.argv[1]
        category = sys.argv[2]
        max_results = int(sys.argv[3]) if len(sys.argv) > 3 else 50
    else:
        print("\nEnter search parameters:")
        location = input("📍 Location (e.g., 'New York, NY'): ").strip()
        category = input("🏷️  Category (e.g., 'restaurants'): ").strip()
        max_input = input("📊 Max results (default 50): ").strip()
        max_results = int(max_input) if max_input else 50
        
    if not location or not category:
        print("❌ Error: Location and category are required!")
        sys.exit(1)
        
    # Run scraper
    scraper = GoogleMapsScraper(headless=True)
    results = await scraper.scrape(location, category, max_results)
    
    if results:
        # Save results
        csv_file = scraper.save_to_csv()
        json_file = scraper.save_to_json()
        
        print("\n" + "="*60)
        print("📊 SCRAPING COMPLETE!")
        print("="*60)
        print(f"   Total businesses scraped: {len(results)}")
        print(f"   CSV file: {csv_file}")
        print(f"   JSON file: {json_file}")
        print("="*60 + "\n")
    else:
        print("\n❌ No results found. Try different search terms.\n")


if __name__ == "__main__":
    asyncio.run(main())
