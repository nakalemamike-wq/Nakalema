import os
import json
import logging
from datetime import datetime, timedelta
from typing import Dict, List, Optional, Tuple
from dataclasses import dataclass
import requests
from enum import Enum

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    handlers=[
        logging.FileHandler('weather_dashboard.log'),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger(__name__)


class WeatherCondition(Enum):
    """Weather condition categories"""
    CLEAR = "Clear"
    CLOUDY = "Cloudy"
    RAINY = "Rainy"
    STORMY = "Stormy"
    SNOWY = "Snowy"
    FOGGY = "Foggy"
    WINDY = "Windy"
    UNKNOWN = "Unknown"


@dataclass
class WeatherData:
    """Current weather information"""
    location: str
    temperature: float
    feels_like: float
    humidity: int
    pressure: int
    wind_speed: float
    wind_direction: int
    cloudiness: int
    precipitation: float
    visibility: int
    condition: str
    description: str
    sunrise: datetime
    sunset: datetime
    timestamp: datetime


@dataclass
class ForecastData:
    """Weather forecast for a specific time"""
    timestamp: datetime
    temperature: float
    feels_like: float
    humidity: int
    pressure: int
    wind_speed: float
    wind_direction: int
    cloudiness: int
    precipitation: float
    condition: str
    description: str


@dataclass
class LocationCoordinates:
    """Geographic coordinates"""
    latitude: float
    longitude: float
    city: str
    country: str
    altitude: Optional[float] = None


class WeatherAPI:
    """Base weather API client"""
    
    def __init__(self, api_key: str):
        self.api_key = api_key
        self.base_url = None
        self.session = requests.Session()
    
    def _make_request(self, endpoint: str, params: Dict) -> Optional[Dict]:
        """Make HTTP request to API"""
        try:
            response = self.session.get(
                f"{self.base_url}{endpoint}",
                params=params,
                timeout=10
            )
            response.raise_for_status()
            return response.json()
        except requests.exceptions.RequestException as e:
            logger.error(f"API request failed: {e}")
            return None
    
    def get_current_weather(self, city: str) -> Optional[WeatherData]:
        """Fetch current weather data"""
        raise NotImplementedError
    
    def get_forecast(self, city: str, days: int = 5) -> Optional[List[ForecastData]]:
        """Fetch weather forecast"""
        raise NotImplementedError
    
    def get_coordinates(self, city: str) -> Optional[LocationCoordinates]:
        """Get coordinates for a city"""
        raise NotImplementedError


class OpenWeatherMapAPI(WeatherAPI):
    """OpenWeatherMap API client"""
    
    def __init__(self, api_key: str):
        super().__init__(api_key)
        self.base_url = "https://api.openweathermap.org/data/2.5"
    
    def get_coordinates(self, city: str) -> Optional[LocationCoordinates]:
        """Get coordinates using geocoding API"""
        endpoint = "/geo/1.0/direct"
        params = {
            'q': city,
            'limit': 1,
            'appid': self.api_key
        }
        
        data = self._make_request(endpoint, params)
        if data and len(data) > 0:
            location = data[0]
            return LocationCoordinates(
                latitude=location['lat'],
                longitude=location['lon'],
                city=location['name'],
                country=location.get('country', 'Unknown'),
                altitude=location.get('altitude')
            )
        
        return None
    
    def get_current_weather(self, city: str) -> Optional[WeatherData]:
        """Fetch current weather for a city"""
        try:
            coords = self.get_coordinates(city)
            if not coords:
                logger.warning(f"Could not find coordinates for {city}")
                return None
            
            endpoint = "/weather"
            params = {
                'lat': coords.latitude,
                'lon': coords.longitude,
                'units': 'metric',
                'appid': self.api_key
            }
            
            data = self._make_request(endpoint, params)
            if not data:
                return None
            
            return WeatherData(
                location=f"{coords.city}, {coords.country}",
                temperature=data['main']['temp'],
                feels_like=data['main']['feels_like'],
                humidity=data['main']['humidity'],
                pressure=data['main']['pressure'],
                wind_speed=data['wind']['speed'],
                wind_direction=data['wind'].get('deg', 0),
                cloudiness=data['clouds']['all'],
                precipitation=data.get('rain', {}).get('1h', 0),
                visibility=data.get('visibility', 0),
                condition=data['weather'][0]['main'],
                description=data['weather'][0]['description'].capitalize(),
                sunrise=datetime.fromtimestamp(data['sys']['sunrise']),
                sunset=datetime.fromtimestamp(data['sys']['sunset']),
                timestamp=datetime.fromtimestamp(data['dt'])
            )
        
        except Exception as e:
            logger.error(f"Failed to fetch current weather: {e}")
            return None
    
    def get_forecast(self, city: str, days: int = 5) -> Optional[List[ForecastData]]:
        """Fetch 5-day weather forecast"""
        try:
            coords = self.get_coordinates(city)
            if not coords:
                logger.warning(f"Could not find coordinates for {city}")
                return None
            
            endpoint = "/forecast"
            params = {
                'lat': coords.latitude,
                'lon': coords.longitude,
                'units': 'metric',
                'appid': self.api_key,
                'cnt': days * 8  # 8 forecasts per day (3-hour intervals)
            }
            
            data = self._make_request(endpoint, params)
            if not data or 'list' not in data:
                return None
            
            forecasts = []
            for item in data['list']:
                forecast = ForecastData(
                    timestamp=datetime.fromtimestamp(item['dt']),
                    temperature=item['main']['temp'],
                    feels_like=item['main']['feels_like'],
                    humidity=item['main']['humidity'],
                    pressure=item['main']['pressure'],
                    wind_speed=item['wind']['speed'],
                    wind_direction=item['wind'].get('deg', 0),
                    cloudiness=item['clouds']['all'],
                    precipitation=item.get('rain', {}).get('3h', 0),
                    condition=item['weather'][0]['main'],
                    description=item['weather'][0]['description'].capitalize()
                )
                forecasts.append(forecast)
            
            return forecasts
        
        except Exception as e:
            logger.error(f"Failed to fetch forecast: {e}")
            return None


class WeatherDashboard:
    """Weather dashboard application"""
    
    def __init__(self, api_key: str, api_provider: str = 'openweathermap'):
        """Initialize dashboard with weather API"""
        self.api_key = api_key
        
        if api_provider.lower() == 'openweathermap':
            self.weather_api = OpenWeatherMapAPI(api_key)
        else:
            raise ValueError(f"Unsupported API provider: {api_provider}")
        
        self.current_weather_cache: Dict[str, WeatherData] = {}
        self.forecast_cache: Dict[str, List[ForecastData]] = {}
        self.cache_time: Dict[str, datetime] = {}
        self.cache_duration = timedelta(minutes=10)
    
    def _is_cache_valid(self, city: str) -> bool:
        """Check if cached data is still valid"""
        if city not in self.cache_time:
            return False
        
        age = datetime.now() - self.cache_time[city]
        return age < self.cache_duration
    
    def get_current_weather(self, city: str, use_cache: bool = True) -> Optional[WeatherData]:
        """Get current weather with caching"""
        if use_cache and self._is_cache_valid(city):
            return self.current_weather_cache.get(city)
        
        weather = self.weather_api.get_current_weather(city)
        
        if weather:
            self.current_weather_cache[city] = weather
            self.cache_time[city] = datetime.now()
        
        return weather
    
    def get_forecast(self, city: str, days: int = 5, use_cache: bool = True) -> Optional[List[ForecastData]]:
        """Get weather forecast with caching"""
        cache_key = f"{city}_{days}"
        
        if use_cache and self._is_cache_valid(city):
            return self.forecast_cache.get(cache_key)
        
        forecast = self.weather_api.get_forecast(city, days)
        
        if forecast:
            self.forecast_cache[cache_key] = forecast
            self.cache_time[city] = datetime.now()
        
        return forecast
    
    def format_current_weather(self, weather: WeatherData) -> str:
        """Format current weather for display"""
        output = f"""
╔═══════════════════════════════════════════════════════╗
║           CURRENT WEATHER DASHBOARD                   ║
╠═══════════════════════════════════════════════════════╣
║ Location: {weather.location:<40}║
║ Temperature: {weather.temperature:.1f}°C (feels like {weather.feels_like:.1f}°C)        ║
║ Condition: {weather.description:<40}║
║ Humidity: {weather.humidity}%                                      ║
║ Pressure: {weather.pressure} hPa                                ║
║ Wind Speed: {weather.wind_speed:.1f} m/s (Direction: {weather.wind_direction}°)          ║
║ Cloudiness: {weather.cloudiness}%                                   ║
║ Visibility: {weather.visibility / 1000:.1f} km                                  ║
║ Precipitation: {weather.precipitation:.1f} mm                                ║
║ Sunrise: {weather.sunrise.strftime('%H:%M:%S'):<35}║
║ Sunset: {weather.sunset.strftime('%H:%M:%S'):<36}║
║ Updated: {weather.timestamp.strftime('%Y-%m-%d %H:%M:%S'):<28}║
╚═══════════════════════════════════════════════════════╝
"""
        return output
    
    def format_forecast(self, forecasts: List[ForecastData]) -> str:
        """Format forecast for display"""
        output = f"""
╔═══════════════════════════════════════════════════════╗
║           5-DAY WEATHER FORECAST                      ║
╠═══════════════════════════════════════════════════════╣
"""
        
        # Group by day
        current_day = None
        for forecast in forecasts:
            day = forecast.timestamp.strftime('%Y-%m-%d')
            time = forecast.timestamp.strftime('%H:%M')
            
            if day != current_day:
                current_day = day
                output += f"║ {day:<51}║\n"
            
            output += f"║ {time} | {forecast.temperature:>5.1f}°C | {forecast.description:<25}║\n"
        
        output += "╚═══════════════════════════════════════════════════════╝\n"
        return output
    
    def get_weather_alerts(self, weather: WeatherData) -> List[str]:
        """Generate weather alerts based on conditions"""
        alerts = []
        
        if weather.temperature < 0:
            alerts.append("⚠️  Freezing temperature - Risk of ice on roads")
        
        if weather.wind_speed > 10:
            alerts.append(f"⚠️  Strong wind warning - {weather.wind_speed:.1f} m/s")
        
        if weather.humidity > 80:
            alerts.append("⚠️  High humidity - Discomfort index elevated")
        
        if weather.precipitation > 5:
            alerts.append(f"⚠️  Heavy rain - {weather.precipitation:.1f} mm precipitation")
        
        if weather.visibility < 1000:
            alerts.append(f"⚠️  Low visibility - {weather.visibility / 1000:.2f} km")
        
        if 'thunderstorm' in weather.condition.lower():
            alerts.append("⚠️  SEVERE - Thunderstorm warning")
        
        if 'tornado' in weather.condition.lower():
            alerts.append("🚨 CRITICAL - Tornado warning")
        
        return alerts
    
    def get_health_index(self, weather: WeatherData) -> Dict[str, str]:
        """Calculate health and comfort indices"""
        indices = {}
        
        # Temperature index
        if weather.temperature < -15:
            indices['temperature'] = "Dangerous"
        elif weather.temperature < 0:
            indices['temperature'] = "Very Cold"
        elif weather.temperature < 10:
            indices['temperature'] = "Cold"
        elif weather.temperature < 20:
            indices['temperature'] = "Cool"
        elif weather.temperature < 30:
            indices['temperature'] = "Comfortable"
        else:
            indices['temperature'] = "Hot"
        
        # Humidity index
        if weather.humidity < 30:
            indices['humidity'] = "Dry"
        elif weather.humidity < 60:
            indices['humidity'] = "Comfortable"
        else:
            indices['humidity'] = "Humid"
        
        # Wind index
        if weather.wind_speed < 2:
            indices['wind'] = "Calm"
        elif weather.wind_speed < 5:
            indices['wind'] = "Light Breeze"
        elif weather.wind_speed < 10:
            indices['wind'] = "Moderate Wind"
        else:
            indices['wind'] = "Strong Wind"
        
        return indices
    
    def export_json(self, city: str, filepath: str):
        """Export weather data to JSON file"""
        try:
            weather = self.get_current_weather(city)
            forecast = self.get_forecast(city)
            
            if not weather:
                logger.error(f"No weather data to export for {city}")
                return False
            
            data = {
                'current': {
                    'location': weather.location,
                    'temperature': weather.temperature,
                    'feels_like': weather.feels_like,
                    'humidity': weather.humidity,
                    'pressure': weather.pressure,
                    'wind_speed': weather.wind_speed,
                    'wind_direction': weather.wind_direction,
                    'cloudiness': weather.cloudiness,
                    'precipitation': weather.precipitation,
                    'condition': weather.condition,
                    'description': weather.description,
                    'timestamp': weather.timestamp.isoformat()
                },
                'forecast': [
                    {
                        'timestamp': f.timestamp.isoformat(),
                        'temperature': f.temperature,
                        'condition': f.condition,
                        'description': f.description,
                        'wind_speed': f.wind_speed,
                        'humidity': f.humidity
                    }
                    for f in (forecast or [])
                ]
            }
            
            with open(filepath, 'w') as f:
                json.dump(data, f, indent=2)
            
            logger.info(f"Weather data exported to {filepath}")
            return True
        
        except Exception as e:
            logger.error(f"Failed to export data: {e}")
            return False


def main():
    """Main entry point"""
    
    # Get API key from environment
    api_key = os.getenv('OPENWEATHER_API_KEY', 'your_api_key_here')
    
    if api_key == 'your_api_key_here':
        print("⚠️  Please set OPENWEATHER_API_KEY environment variable")
        print("Get your free API key from: https://openweathermap.org/api")
        return
    
    # Initialize dashboard
    dashboard = WeatherDashboard(api_key)
    
    # Cities to monitor
    cities = ['London', 'New York', 'Tokyo', 'Sydney', 'Dubai']
    
    print("\n" + "="*60)
    print("WEATHER DASHBOARD - MULTI-CITY MONITORING")
    print("="*60)
    
    for city in cities:
        print(f"\n🌍 Fetching weather for {city}...")
        
        # Get current weather
        weather = dashboard.get_current_weather(city)
        if weather:
            print(dashboard.format_current_weather(weather))
            
            # Get health indices
            indices = dashboard.get_health_index(weather)
            print("Health & Comfort Indices:")
            for index, value in indices.items():
                print(f"  • {index.capitalize()}: {value}")
            
            # Get alerts
            alerts = dashboard.get_weather_alerts(weather)
            if alerts:
                print("\nWeather Alerts:")
                for alert in alerts:
                    print(f"  {alert}")
            
            # Export to JSON
            dashboard.export_json(city, f"weather_{city.lower()}.json")
        
        else:
            print(f"❌ Failed to fetch weather for {city}")
    
    # Get forecast for first city
    if cities:
        print(f"\n📊 Fetching 5-day forecast for {cities[0]}...")
        forecast = dashboard.get_forecast(cities[0])
        if forecast:
            print(dashboard.format_forecast(forecast))


if __name__ == '__main__':
    main()
