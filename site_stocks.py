"""Names, groupings and one-line descriptions shown on the website. Sector groups are ours, as of today."""
SECTORS = ["Banks", "Finance", "IT services", "Pharma", "Autos", "Consumer goods", "Paints, jewellery and adhesives", "Metals",
           "Oil and gas", "Power", "Cement", "Engineering"]
STOCKS = {
    "HDFCBANK": ("HDFC Bank", "Banks", "A private bank serving households and businesses. HDFC, the home-loan company, merged into it in 2023."),
    "ICICIBANK": ("ICICI Bank", "Banks", "A private bank offering loans, deposits, cards and payments."),
    "AXISBANK": ("Axis Bank", "Banks", "A private bank serving households, small firms and large companies."),
    "SBIN": ("State Bank of India", "Banks", "A bank majority-owned by the Government of India, with branches across the country."),
    "KOTAKBANK": ("Kotak Mahindra Bank", "Banks", "A private bank whose group also runs broking, insurance and fund businesses."),
    "INDUSINDBK": ("IndusInd Bank", "Banks", "A private bank known for vehicle loans and microfinance."),
    "BANKBARODA": ("Bank of Baroda", "Banks", "A government-owned bank. Vijaya Bank and Dena Bank merged into it in 2019."),
    "PNB": ("Punjab National Bank", "Banks", "A government-owned bank. Two other state-owned banks merged into it in 2020."),
    "BAJFINANCE": ("Bajaj Finance", "Finance", "A lender for consumer purchases, small businesses and homes."),
    "BAJAJFINSV": ("Bajaj Finserv", "Finance", "The holding company for Bajaj Finance and the group's insurance businesses."),
    "TCS": ("Tata Consultancy Services", "IT services", "An IT services and consulting company in the Tata group."),
    "INFY": ("Infosys", "IT services", "An IT services and consulting company based in Bengaluru."),
    "WIPRO": ("Wipro", "IT services", "An IT services and consulting company based in Bengaluru."),
    "HCLTECH": ("HCLTech", "IT services", "An IT services, engineering and software company based in Noida."),
    "TECHM": ("Tech Mahindra", "IT services", "An IT services company in the Mahindra group, with a large telecom business."),
    "SUNPHARMA": ("Sun Pharma", "Pharma", "A maker of generic and speciality medicines."),
    "CIPLA": ("Cipla", "Pharma", "A medicine maker known for respiratory treatments."),
    "DRREDDY": ("Dr. Reddy's", "Pharma", "A maker of generic medicines and drug ingredients, based in Hyderabad."),
    "LUPIN": ("Lupin", "Pharma", "A maker of generic medicines, based in Mumbai."),
    "DIVISLAB": ("Divi's Laboratories", "Pharma", "A maker of drug ingredients for other medicine companies."),
    "MARUTI": ("Maruti Suzuki", "Autos", "A passenger-car maker controlled by Suzuki of Japan."),
    "M&M": ("Mahindra & Mahindra", "Autos", "A maker of SUVs, commercial vehicles and tractors."),
    "BAJAJ-AUTO": ("Bajaj Auto", "Autos", "A maker of motorcycles and three-wheelers."),
    "EICHERMOT": ("Eicher Motors", "Autos", "The maker of Royal Enfield motorcycles, with a truck and bus joint venture."),
    "HEROMOTOCO": ("Hero MotoCorp", "Autos", "A maker of motorcycles and scooters."),
    "HINDUNILVR": ("Hindustan Unilever", "Consumer goods", "A maker of soaps, detergents, foods and personal-care products."),
    "NESTLEIND": ("Nestlé India", "Consumer goods", "A food company whose brands include Maggi and Nescafé."),
    "BRITANNIA": ("Britannia", "Consumer goods", "A maker of biscuits, bread and dairy products."),
    "DABUR": ("Dabur", "Consumer goods", "A maker of Ayurvedic, personal-care and food products."),
    "TITAN": ("Titan", "Paints, jewellery and adhesives", "A jewellery, watch and eyewear company in the Tata group, owner of Tanishq."),
    "ASIANPAINT": ("Asian Paints", "Paints, jewellery and adhesives", "A maker of paints and home-decor products."),
    "PIDILITIND": ("Pidilite", "Paints, jewellery and adhesives", "A maker of adhesives and sealants, including Fevicol."),
    "TATASTEEL": ("Tata Steel", "Metals", "A steel maker with operations in India and Europe."),
    "JSWSTEEL": ("JSW Steel", "Metals", "A steel maker in the JSW group."),
    "HINDALCO": ("Hindalco", "Metals", "An aluminium and copper company in the Aditya Birla group, owner of Novelis."),
    "SAIL": ("Steel Authority of India", "Metals", "A government-owned steel maker."),
    "ONGC": ("ONGC", "Oil and gas", "A government-owned oil and gas producer."),
    "BPCL": ("Bharat Petroleum", "Oil and gas", "A government-owned refiner and fuel retailer."),
    "IOC": ("Indian Oil", "Oil and gas", "A government-owned refiner, pipeline operator and fuel retailer."),
    "GAIL": ("GAIL", "Oil and gas", "A government-owned natural-gas transport and marketing company."),
    "NTPC": ("NTPC", "Power", "A government-owned electricity generator."),
    "POWERGRID": ("Power Grid", "Power", "A government-owned company that carries electricity between states."),
    "TATAPOWER": ("Tata Power", "Power", "A Tata group company that generates and distributes electricity."),
    "ULTRACEMCO": ("UltraTech Cement", "Cement", "A cement maker in the Aditya Birla group."),
    "SHREECEM": ("Shree Cement", "Cement", "A cement maker based in Kolkata."),
    "AMBUJACEM": ("Ambuja Cements", "Cement", "A cement maker in the Adani group."),
    "ACC": ("ACC", "Cement", "A cement maker in the Adani group, controlled by Ambuja Cements."),
    "LT": ("Larsen & Toubro", "Engineering", "An engineering and construction company."),
}
EXCLUDED = {"RELIANCE": "Reliance Industries", "ITC": "ITC", "BHARTIARTL": "Bharti Airtel"}
NOTES = {"HINDUNILVR": "It spun off its ice-cream business on 5 December 2025. Our price source does not adjust for that, so later pair tests leave it out and its 2025 return does not include the new shares.",
         "INDUSINDBK": "It jumped about 45% in one day in March 2020. Our safety rule treats a move that large as a possible data error, so it was left out of tests until 2022."}


def slug(name: str) -> str:
    import re
    import unicodedata
    s = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode().lower().replace("&", "and").replace("'", "")
    return re.sub(r"[^a-z0-9]+", "-", s).strip("-")
