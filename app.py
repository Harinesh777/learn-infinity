
import os
import json
import re
import threading
import time
from dotenv import load_dotenv
from flask import Flask, render_template, request, jsonify, session, redirect, url_for, flash
from flask_mysqldb import MySQL
from werkzeug.security import generate_password_hash, check_password_hash
from werkzeug.utils import secure_filename

# Optional imports for OCR functionality
try:
    import cv2
    import numpy as np
    from PIL import Image
    import pytesseract
    import tensorflow as tf
    OCR_AVAILABLE = True
except ImportError as e:
    print(f"Warning: OCR dependencies not available: {e}")
    print("OCR functionality will be disabled. Install required packages: pip install opencv-python tensorflow pytesseract")
    OCR_AVAILABLE = False

load_dotenv()

# Configure Tesseract path for Windows (adjust path as needed)
if OCR_AVAILABLE:
    try:
        # Try to find tesseract executable
        if os.name == 'nt':  # Windows
            tesseract_paths = [
                r'C:\Program Files\Tesseract-OCR\tesseract.exe',
                r'C:\Program Files (x86)\Tesseract-OCR\tesseract.exe',
                'tesseract'  # If in PATH
            ]
            for path in tesseract_paths:
                try:
                    pytesseract.pytesseract.tesseract_cmd = path
                    # Test if tesseract works
                    pytesseract.get_tesseract_version()
                    print(f"Tesseract found at: {path}")
                    break
                except:
                    continue
            else:
                print("Warning: Tesseract not found. Please install Tesseract OCR.")
                OCR_AVAILABLE = False
    except Exception as e:
        print(f"Warning: Tesseract configuration failed: {e}")
        OCR_AVAILABLE = False

app = Flask(__name__)

# Add a custom filter for JSON parsing in templates
@app.template_filter('from_json')
def from_json(value):
    try:
        return json.loads(value) if value else []
    except:
        return []

# Configuration
app.config['SECRET_KEY'] = os.environ.get('SECRET_KEY') or 'your-secret-key-here'
app.config['MYSQL_HOST'] = os.environ.get('MYSQL_HOST') or 'localhost'
app.config['MYSQL_USER'] = os.environ.get('MYSQL_USER') or 'root'
app.config['MYSQL_PASSWORD'] = os.environ.get('MYSQL_PASSWORD') or 'admin@123'
app.config['MYSQL_DB'] = os.environ.get('MYSQL_DB') or 'career_advisor'
app.config['MYSQL_CURSORCLASS'] = 'DictCursor'

# Hardcoded Admin Credentials
ADMIN_USERNAME = 'admin'
ADMIN_PASSWORD = 'admin123'

# File upload configuration
app.config['UPLOAD_FOLDER'] = 'uploads'
app.config['MAX_CONTENT_LENGTH'] = 5 * 1024 * 1024  # 5MB max file size
ALLOWED_EXTENSIONS = {'pdf', 'png', 'jpg', 'jpeg'}

# Create uploads directory if it doesn't exist
if not os.path.exists(app.config['UPLOAD_FOLDER']):
    os.makedirs(app.config['UPLOAD_FOLDER'])

# Initialize MySQL
mysql = MySQL(app)

# Database helper functions
def get_db_connection():
    """Get database connection"""
    return mysql.connection

def get_cursor():
    """Get database cursor"""
    return mysql.connection.cursor()

def allowed_file(filename):
    """Check if file extension is allowed"""
    return '.' in filename and filename.rsplit('.', 1)[1].lower() in ALLOWED_EXTENSIONS

def preprocess_image(image_path):
    """Preprocess image for better OCR accuracy - optimized for speed"""
    if not OCR_AVAILABLE:
        return None
        
    try:
        # Read image using OpenCV
        img = cv2.imread(image_path)
        if img is None:
            return None
            
        # Resize large images to speed up processing
        height, width = img.shape[:2]
        if height > 1500 or width > 1500:
            scale_factor = min(1500/height, 1500/width)
            new_width = int(width * scale_factor)
            new_height = int(height * scale_factor)
            img = cv2.resize(img, (new_width, new_height))
            
        # Convert to grayscale
        gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
        
        # Simple thresholding for faster processing
        _, thresh = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
        
        return thresh
    except Exception as e:
        print(f"Error preprocessing image: {e}")
        return None

def extract_marks_from_image(image_path, class_type):
    """Extract marks from marksheet image using OCR - optimized for speed"""
    if not OCR_AVAILABLE:
        print("OCR not available, skipping image processing")
        return None
        
    try:
        # Quick file size check - if too large, skip OCR
        file_size = os.path.getsize(image_path) / (1024 * 1024)  # Size in MB
        if file_size > 10:  # If larger than 10MB
            print("File too large for quick processing")
            return None
            
        # Preprocess the image
        processed_img = preprocess_image(image_path)
        if processed_img is None:
            return None
            
        # Fast OCR configuration
        custom_config = r'--oem 3 --psm 6 -l eng'
        
        # Extract text from image with longer timeout
        try:
            text = pytesseract.image_to_string(processed_img, config=custom_config, timeout=15)
        except Exception as ocr_error:
            print(f"OCR extraction failed or timed out: {ocr_error}")
            return None
        
        if not text or len(text.strip()) < 5:
            print("No significant text extracted from image")
            return None
            
        print(f"Extracted text: {text[:100]}...")  # Debug: show first 100 chars
        
        # Process extracted text to find marks
        marks_data = parse_marksheet_text(text, class_type)
        
        # If OCR didn't extract enough subjects, show manual entry with what we found
        expected_subject_count = 5 if class_type == '10th' else 13
        if len(marks_data) < 3:  # If less than 3 subjects found
            print(f"Debug - OCR found only {len(marks_data)} subjects, switching to manual entry")
            return None  # This will trigger manual entry fallback
        
        return marks_data
        
    except Exception as e:
        print(f"Error extracting marks from image: {e}")
        return None

def parse_marksheet_text(text, class_type):
    """Parse OCR text to extract subject marks with improved accuracy"""
    marks_data = {}
    
    print(f"Debug - OCR extracted text: {text[:500]}...")  # Debug output
    
    # Define subject patterns based on class
    if class_type == '10th':
        subjects = {
            'english': ['english', 'eng', 'angrezi'],
            'mathematics': ['mathematics', 'math', 'maths', 'ganit'],
            'science': ['science', 'sci', 'vigyan'],
            'social_science': ['social science', 'social', 'sst', 'history', 'geography', 'civics', 'samajik'],
            'hindi_regional_language': ['hindi', 'regional language', 'lang', 'bhasha']
        }
    else:  # 12th class
        subjects = {
            'english': ['english', 'eng'],
            'mathematics': ['mathematics', 'math', 'maths'],
            'physics': ['physics', 'phy'],
            'chemistry': ['chemistry', 'chem'],
            'biology': ['biology', 'bio'],
            'computer_science': ['computer science', 'computer', 'cs', 'informatics'],
            'economics': ['economics', 'eco'],
            'accountancy': ['accountancy', 'accounts', 'acc'],
            'business_studies': ['business studies', 'business', 'bs'],
            'history': ['history', 'hist'],
            'geography': ['geography', 'geo'],
            'political_science': ['political science', 'political', 'pol sci'],
            'psychology': ['psychology', 'psycho']
        }
    
    # Clean and split text into lines
    lines = text.replace('\n', ' ').split()
    text_lower = text.lower()
    
    # More aggressive pattern matching for marks
    # Pattern 1: Look for "Subject: XX" or "Subject XX"
    for subject_key, subject_variants in subjects.items():
        for variant in subject_variants:
            # Try different patterns
            patterns = [
                rf'{variant}\s*:?\s*([0-9]{{1,3}})',  # Subject: 85
                rf'{variant}\s+([0-9]{{1,3}})\s*/',   # Subject 85/100
                rf'{variant}\s+([0-9]{{1,3}})\s*%',   # Subject 85%
                rf'{variant}\s+([0-9]{{1,3}})\s*(?:marks|out)',  # Subject 85 marks
            ]
            
            for pattern in patterns:
                matches = re.finditer(pattern, text_lower)
                for match in matches:
                    mark = int(match.group(1))
                    if 0 <= mark <= 100 and f'marks_{subject_key}' not in marks_data:
                        marks_data[f'marks_{subject_key}'] = str(mark)
                        print(f"Debug - Found {subject_key}: {mark} using pattern {pattern}")
                        break
                if f'marks_{subject_key}' in marks_data:
                    break
    
    # Pattern 2: Look for number sequences and try to match with nearby subject names
    numbers = re.findall(r'\b([0-9]{1,3})\b', text)
    words = text_lower.split()
    
    for i, word in enumerate(words):
        for subject_key, subject_variants in subjects.items():
            if f'marks_{subject_key}' not in marks_data:  # Only if not already found
                for variant in subject_variants:
                    if variant in word or word in variant:
                        # Look for numbers within 5 words before or after
                        start_idx = max(0, i-5)
                        end_idx = min(len(words), i+6)
                        context_words = words[start_idx:end_idx]
                        
                        for context_word in context_words:
                            if re.match(r'^[0-9]{1,3}$', context_word):
                                mark = int(context_word)
                                if 0 <= mark <= 100:
                                    marks_data[f'marks_{subject_key}'] = str(mark)
                                    print(f"Debug - Found {subject_key}: {mark} using context matching")
                                    break
                        break
    
    print(f"Debug - OCR extracted marks: {marks_data}")
    return marks_data

def enhance_ocr_with_ml(image_path):
    """Use TensorFlow for additional image enhancement and validation"""
    if not OCR_AVAILABLE:
        return None
        
    try:
        # Load and preprocess image for ML model
        img = tf.io.read_file(image_path)
        img = tf.image.decode_image(img, channels=3)
        img = tf.cast(img, tf.float32) / 255.0
        
        # Resize image to standard size
        img = tf.image.resize(img, [224, 224])
        
        # Add batch dimension
        img = tf.expand_dims(img, 0)
        
        # Here you could use a pre-trained model for document classification
        # or text detection. For now, we'll use basic image enhancement
        
        # Convert back to numpy for OpenCV processing
        img_np = (img.numpy()[0] * 255).astype(np.uint8)
        
        return img_np
        
    except Exception as e:
        print(f"Error in ML enhancement: {e}")
        return None

def validate_extracted_marks(marks_data, class_type):
    """Validate and clean extracted marks data"""
    validated_marks = {}
    
    # Define expected subjects for validation
    if class_type == '10th':
        expected_subjects = ['english', 'mathematics', 'science', 'social_science', 'hindi_regional_language']
    else:
        expected_subjects = ['english', 'mathematics', 'physics', 'chemistry', 'biology', 
                           'computer_science', 'economics', 'accountancy', 'business_studies',
                           'history', 'geography', 'political_science', 'psychology']
    
    # Validate each extracted mark
    for key, value in marks_data.items():
        if key.startswith('marks_'):
            subject = key.replace('marks_', '')
            try:
                mark = int(value)
                if 0 <= mark <= 100 and subject in expected_subjects:
                    validated_marks[key] = str(mark)
            except ValueError:
                continue
    
    return validated_marks

def analyze_marks(marks_data, class_type):
    """Analyze marks and provide career recommendations"""
    analysis = {
        'total_marks': 0,
        'percentage': 0,
        'strengths': [],
        'recommended_streams': [],
        'career_suggestions': []
    }
    
    # Define proper subject name mapping
    subject_name_mapping = {
        'english': 'English',
        'mathematics': 'Mathematics', 
        'science': 'Science',
        'social_science': 'Social Science',
        'hindi_regional_language': 'Hindi/Regional Language',
        'physics': 'Physics',
        'chemistry': 'Chemistry',
        'biology': 'Biology',
        'computer_science': 'Computer Science',
        'economics': 'Economics',
        'accountancy': 'Accountancy',
        'business_studies': 'Business Studies',
        'history': 'History',
        'geography': 'Geography',
        'political_science': 'Political Science',
        'psychology': 'Psychology'
    }
    
    # Calculate total and percentage with proper subject name mapping
    subjects_marks = {}
    for k, v in marks_data.items():
        if k.startswith('marks_') and v and v.strip():  # Ensure value is not empty
            subject_key = k.replace('marks_', '')
            proper_name = subject_name_mapping.get(subject_key, subject_key.replace('_', ' ').title())
            try:
                mark_value = int(v.strip())  # Convert to int to validate
                if 0 <= mark_value <= 100:  # Validate range
                    subjects_marks[proper_name] = str(mark_value)
            except (ValueError, TypeError):
                print(f"Debug - Skipping invalid mark for {proper_name}: {v}")  # Debug output
                continue
    
    print(f"Debug - Processed subjects_marks: {subjects_marks}")  # Debug output
    
    if subjects_marks:
        total_marks = sum(int(mark) for mark in subjects_marks.values())
        num_subjects = len(subjects_marks)
        percentage = (total_marks / (num_subjects * 100)) * 100
        
        analysis['total_marks'] = total_marks
        analysis['percentage'] = round(percentage, 2)
        analysis['subject_marks'] = subjects_marks
        
        print(f"Debug - Total marks: {total_marks}, Subjects: {num_subjects}, Percentage: {percentage}")  # Debug output
        
        # Identify strengths (subjects with >75% marks)
        strengths = [subject for subject, marks in subjects_marks.items() 
                    if int(marks) >= 75]
        analysis['strengths'] = strengths
        
        print(f"Debug - Strengths: {strengths}")  # Debug output
        
        # Recommend streams based on performance
        if class_type == '10th':
            analysis['recommended_streams'] = recommend_streams_10th(subjects_marks, percentage)
        elif class_type == '12th':
            analysis['recommended_streams'] = recommend_streams_12th(subjects_marks, percentage)
        
        print(f"Debug - Recommended streams: {analysis['recommended_streams']}")  # Debug output
        
        # Ensure we always have at least one recommendation
        if not analysis['recommended_streams']:
            analysis['recommended_streams'] = get_default_recommendations(class_type, percentage)
    
    return analysis

def get_default_recommendations(class_type, percentage):
    """Provide default recommendations when specific subject analysis fails"""
    if class_type == '10th':
        if percentage >= 80:
            return [{
                'stream': 'Science (PCM/PCB)',
                'suitability': 'High',
                'reason': f'Excellent overall performance ({percentage}%) - Science stream offers excellent opportunities',
                'career_options': ['Engineering', 'Medical', 'Research', 'Technology']
            }]
        elif percentage >= 65:
            return [{
                'stream': 'Commerce',
                'suitability': 'High',
                'reason': f'Good overall performance ({percentage}%) - Commerce offers diverse career paths',
                'career_options': ['Business', 'Banking', 'Accounting', 'Management']
            }]
        else:
            return [{
                'stream': 'Arts/Vocational',
                'suitability': 'Medium',
                'reason': f'Focus on skill development and explore your interests',
                'career_options': ['Creative Arts', 'Skill Development', 'Vocational Training']
            }]
    else:  # 12th class
        if percentage >= 80:
            return [{
                'stream': 'Engineering/Medical',
                'suitability': 'High',
                'reason': f'Excellent performance ({percentage}%) - Consider competitive entrance exams',
                'career_options': ['Engineering', 'Medical', 'Research', 'Technology']
            }]
        elif percentage >= 65:
            return [{
                'stream': 'Bachelor\'s Degree',
                'suitability': 'High',
                'reason': f'Good performance ({percentage}%) - Various degree options available',
                'career_options': ['B.Tech', 'B.Com', 'B.A', 'BBA', 'B.Sc']
            }]
        else:
            return [{
                'stream': 'Diploma/Skill-based Courses',
                'suitability': 'Medium',
                'reason': f'Focus on practical skills and professional development',
                'career_options': ['Diploma courses', 'Certification programs', 'Skill development']
            }]

def recommend_streams_10th(subjects_marks, percentage):
    """Recommend the BEST stream for 10th class students - returns only ONE recommendation"""
    recommendations = []
    
    print(f"Debug - 10th class subjects_marks received: {subjects_marks}")  # Debug output
    
    # Convert string values to integers with proper defaults
    try:
        math_score = int(subjects_marks.get('Mathematics', '0'))
        science_score = int(subjects_marks.get('Science', '0'))
        english_score = int(subjects_marks.get('English', '0'))
        social_score = int(subjects_marks.get('Social Science', '0'))
        
        print(f"Debug - 10th scores: Math={math_score}, Science={science_score}, English={english_score}, Social={social_score}")  # Debug output
    except (ValueError, TypeError) as e:
        print(f"Debug - Error converting scores: {e}")  # Debug output
        # If conversion fails, return default recommendations
        return []
    
    # Science stream recommendation
    if math_score >= 70 and science_score >= 70:
        score = (math_score + science_score) / 2
        recommendations.append({
            'stream': 'Science (PCM/PCB)',
            'course': 'Science Stream',
            'suitability': 'High' if score >= 80 else 'Medium',
            'reason': f'Excellent aptitude for Science stream with Math ({math_score}%) and Science ({science_score}%)',
            'career_options': ['Engineering (IIT/NIT)', 'Medical (NEET)', 'Research Scientist', 'Data Science', 'Biotechnology'],
            'higher_education': 'B.Tech, MBBS, B.Sc, Integrated M.Sc, B.Pharmacy',
            'government_exams': 'JEE Main/Advanced, NEET, KVPY, NTSE, Olympiads',
            'skills_required': 'Analytical thinking, Problem solving, Mathematics, Scientific reasoning, Logical thinking',
            'score': score + (10 if score >= 80 else 0)  # Bonus for high scores
        })
    
    # Commerce stream recommendation
    if math_score >= 60 and english_score >= 65:
        score = (math_score + english_score) / 2
        recommendations.append({
            'stream': 'Commerce',
            'course': 'Commerce Stream',
            'suitability': 'High' if score >= 75 else 'Medium',
            'reason': f'Strong analytical and communication skills - Math ({math_score}%) and English ({english_score}%)',
            'career_options': ['Chartered Accountancy (CA)', 'Business Management', 'Banking & Finance', 'Economics', 'Company Secretary'],
            'higher_education': 'B.Com, BBA, CA, CS, CMA, B.Econ',
            'government_exams': 'Banking Exams (SBI PO, IBPS), SSC CGL, CA Foundation, CS Foundation',
            'skills_required': 'Analytical thinking, Mathematical skills, Communication, Business acumen, Attention to detail',
            'score': score + (5 if math_score >= 70 else 0)  # Bonus for good math
        })
    
    # Arts/Humanities stream recommendation
    if english_score >= 65 and social_score >= 65:
        score = (english_score + social_score) / 2
        recommendations.append({
            'stream': 'Arts/Humanities',
            'course': 'Arts Stream',
            'suitability': 'High' if score >= 75 else 'Medium',
            'reason': f'Strong language and social awareness - English ({english_score}%) and Social Science ({social_score}%)',
            'career_options': ['Civil Services (IAS/IPS)', 'Journalism', 'Psychology', 'Law', 'Literature & Teaching'],
            'higher_education': 'B.A, B.A LLB, B.Journalism, B.Psychology, M.A, Ph.D',
            'government_exams': 'UPSC (Civil Services), State PSC, UGC NET, Judicial Services',
            'skills_required': 'Communication, Critical thinking, Writing skills, Social awareness, Empathy',
            'score': score + (5 if english_score >= 75 else 0)  # Bonus for excellent English
        })
    
    # If overall percentage is excellent, prioritize based on highest scoring subjects
    if percentage >= 85:
        best_subject = max([(math_score, 'Science'), (english_score, 'Arts'), (math_score, 'Commerce')], key=lambda x: x[0])
        if best_subject[0] >= 85:
            return [{
                'stream': f'{best_subject[1]} (Top Choice)',
                'course': f'{best_subject[1]} Stream - Top Performer',
                'suitability': 'High',
                'reason': f'Outstanding overall performance ({percentage}%) with exceptional strength in {best_subject[1].lower()}-related subjects',
                'career_options': ['Premium colleges available', 'Multiple scholarship opportunities', 'Top-tier career prospects'],
                'higher_education': 'Top universities and institutes available',
                'government_exams': 'Eligible for all competitive exams',
                'skills_required': 'Excellence across all domains',
                'score': percentage
            }]
    
    # Return the BEST recommendation (highest score)
    if recommendations:
        best_recommendation = max(recommendations, key=lambda x: x.get('score', 0))
        # Remove the internal score before returning
        del best_recommendation['score']
        return [best_recommendation]
    else:
        return [{
            'stream': 'Vocational/Skill-based Courses',
            'course': 'Skill Development Program',
            'suitability': 'Medium',
            'reason': 'Focus on developing practical skills and discovering your interests through hands-on learning',
            'career_options': ['ITI Courses', 'Polytechnic Diploma', 'Skill Development Programs', 'Entrepreneurship', 'Creative Arts'],
            'higher_education': 'Diploma to Degree bridge courses, Professional certifications',
            'government_exams': 'ITI entrance exams, Skill development schemes',
            'skills_required': 'Practical skills, Creativity, Hands-on learning, Adaptability'
        }]

def recommend_streams_12th(subjects_marks, percentage):
    """Recommend the BEST career path for 12th class students - returns only ONE recommendation"""
    recommendations = []
    
    # Convert string values to integers with proper error handling
    try:
        # Check for science subjects - convert to int with defaults
        physics = int(subjects_marks.get('Physics', '0'))
        chemistry = int(subjects_marks.get('Chemistry', '0'))
        biology = int(subjects_marks.get('Biology', '0'))
        math = int(subjects_marks.get('Mathematics', '0'))
        computer = int(subjects_marks.get('Computer Science', '0'))
        
        # Check for commerce subjects
        economics = int(subjects_marks.get('Economics', '0'))
        accountancy = int(subjects_marks.get('Accountancy', '0'))
        business = int(subjects_marks.get('Business Studies', '0'))
        
        # Check for arts subjects
        history = int(subjects_marks.get('History', '0'))
        geography = int(subjects_marks.get('Geography', '0'))
        psychology = int(subjects_marks.get('Psychology', '0'))
        political = int(subjects_marks.get('Political Science', '0'))
        english = int(subjects_marks.get('English', '0'))
    except (ValueError, TypeError):
        # If conversion fails, return empty list for default recommendations
        return []
    
    # Engineering recommendations
    if physics >= 70 and chemistry >= 70 and math >= 70:
        pcm_avg = (physics + chemistry + math) / 3
        recommendations.append({
            'stream': 'Engineering (B.Tech)',
            'course': 'B.Tech Engineering',
            'suitability': 'High' if pcm_avg >= 80 else 'Medium',
            'reason': f'Outstanding PCM performance - Physics ({physics}%), Chemistry ({chemistry}%), Math ({math}%)',
            'career_options': ['Software Engineering (Top IT companies)', 'AI/ML Engineer', 'Mechanical Engineering', 'Civil Engineering', 'Electrical Engineering'],
            'higher_education': 'M.Tech, MBA, MS abroad, Ph.D in Engineering',
            'government_exams': 'GATE, ESE, PSU Exams, ISRO, DRDO',
            'skills_required': 'Problem solving, Analytical thinking, Mathematics, Programming, Innovation',
            'score': pcm_avg + (15 if pcm_avg >= 85 else 10 if pcm_avg >= 80 else 5)
        })
    
    # Medical recommendations
    if physics >= 70 and chemistry >= 70 and biology >= 70:
        pcb_avg = (physics + chemistry + biology) / 3
        recommendations.append({
            'stream': 'Medical (MBBS/BDS)',
            'course': 'MBBS/Medical Sciences',
            'suitability': 'High' if pcb_avg >= 85 else 'Medium',
            'reason': f'Excellent PCB combination - Physics ({physics}%), Chemistry ({chemistry}%), Biology ({biology}%)',
            'career_options': ['MBBS Doctor', 'Dentist (BDS)', 'Pharmacist', 'Medical Research', 'Biotechnology'],
            'higher_education': 'MD, MS, DM, MCh, Ph.D in Medical Sciences',
            'government_exams': 'NEET PG, AIIMS PG, FMGE, Medical Officer exams',
            'skills_required': 'Empathy, Attention to detail, Scientific knowledge, Communication, Continuous learning',
            'score': pcb_avg + (20 if pcb_avg >= 90 else 15 if pcb_avg >= 85 else 10)
        })
    
    # Computer Science specific (highly valued in current market)
    if computer >= 75:
        cs_score = computer + (math * 0.3) + (physics * 0.2)  # Weighted score
        recommendations.append({
            'stream': 'Computer Science/IT',
            'course': 'B.Tech Computer Science',
            'suitability': 'High',
            'reason': f'Exceptional Computer Science skills ({computer}%) - High demand field',
            'career_options': ['Software Development (Google, Microsoft)', 'Data Science', 'Cybersecurity', 'AI/ML Specialist', 'Product Management'],
            'higher_education': 'M.Tech CSE, MBA Tech, MS in Computer Science abroad',
            'government_exams': 'GATE CSE, ISRO Computer Science, DRDO Computer Science',
            'skills_required': 'Programming, Logical thinking, Problem solving, Mathematics, Innovation',
            'score': cs_score + 25  # High bonus for CS in current market
        })
    
    # Commerce career recommendations
    if economics >= 65 or accountancy >= 65 or business >= 65:
        commerce_scores = [s for s in [economics, accountancy, business] if s > 0]
        commerce_avg = sum(commerce_scores) / len(commerce_scores) if commerce_scores else 0
        recommendations.append({
            'stream': 'Commerce/Business',
            'course': 'B.Com/BBA',
            'suitability': 'High' if commerce_avg >= 75 else 'Medium',
            'reason': f'Strong business acumen - Economics ({economics}%), Accountancy ({accountancy}%), Business ({business}%)',
            'career_options': ['Chartered Accountancy (CA)', 'MBA from IIM', 'Investment Banking', 'Financial Analysis', 'Business Consulting'],
            'higher_education': 'MBA, CA, CS, CMA, M.Com, Ph.D Commerce',
            'government_exams': 'Banking Exams (SBI PO, IBPS), SSC CGL, RBI Grade B',
            'skills_required': 'Analytical thinking, Mathematical skills, Business acumen, Communication, Leadership',
            'score': commerce_avg + (10 if commerce_avg >= 80 else 5)
        })
    
    # Arts/Social Science recommendations
    arts_subjects = [history, geography, psychology, political, english]
    arts_scores = [s for s in arts_subjects if s > 0]
    if arts_scores and max(arts_scores) >= 65:
        arts_avg = sum(arts_scores) / len(arts_scores)
        recommendations.append({
            'stream': 'Arts/Social Sciences',
            'course': 'B.A/B.A LLB',
            'suitability': 'High' if arts_avg >= 75 else 'Medium',
            'reason': f'Strong humanities foundation with excellent analytical and communication skills',
            'career_options': ['Civil Services (IAS/IPS)', 'Journalism & Media', 'Psychology & Counseling', 'Law (LLB)', 'International Relations'],
            'higher_education': 'M.A, B.A LLB, M.Phil, Ph.D, Journalism Masters',
            'government_exams': 'UPSC (IAS/IPS), State PSC, UGC NET, Judicial Services',
            'skills_required': 'Critical thinking, Communication, Writing skills, Social awareness, Research abilities',
            'score': arts_avg + (8 if english >= 80 else 5)
        })
    
    # Return the BEST recommendation (highest score)
    if recommendations:
        best_recommendation = max(recommendations, key=lambda x: x.get('score', 0))
        # Remove the internal score before returning
        del best_recommendation['score']
        return [best_recommendation]
    else:
        return [{
            'stream': 'Foundation/Skill Development Courses',
            'course': 'Diploma/Foundation Program',
            'suitability': 'Medium',
            'reason': 'Focus on building strong foundations and exploring practical skills for career growth',
            'career_options': ['Diploma in Engineering', 'Professional Certification Courses', 'Skill-based Training Programs', 'Entrepreneurship Development'],
            'higher_education': 'Diploma to Degree programs, Professional certifications, Lateral entry to B.Tech',
            'government_exams': 'Polytechnic entrance exams, Skill development schemes, Technical assistant posts',
            'skills_required': 'Practical skills, Adaptability, Learning agility, Technical aptitude'
        }]

def get_default_career_paths():
    """Get default career paths to display when database is empty"""
    return [
        {
            'id': 1,
            'stream': 'Science',
            'course': 'B.Tech Computer Science',
            'jobs': 'Software Engineer, Data Scientist, System Analyst, AI/ML Engineer, Cybersecurity Specialist',
            'higher_education': 'M.Tech, MBA, MS in Computer Science, Ph.D in Computer Science',
            'government_exams': 'GATE, Civil Services, ISRO, DRDO, PSU Exams',
            'skills_required': 'Programming, Problem Solving, Mathematics, Logical Thinking, Communication'
        },
        {
            'id': 2,
            'stream': 'Science',
            'course': 'MBBS (Medical)',
            'jobs': 'Doctor, Surgeon, Medical Officer, Specialist, Medical Researcher',
            'higher_education': 'MD, MS, DM, MCh, Ph.D in Medical Sciences',
            'government_exams': 'NEET PG, AIIMS PG, Civil Services (Medical Officer)',
            'skills_required': 'Empathy, Attention to Detail, Communication, Continuous Learning, Physical Stamina'
        },
        {
            'id': 3,
            'stream': 'Commerce',
            'course': 'Chartered Accountancy (CA)',
            'jobs': 'Chartered Accountant, Financial Analyst, Tax Consultant, Auditor, CFO',
            'higher_education': 'CPA, CFA, MBA Finance, Ph.D in Commerce',
            'government_exams': 'Banking Exams, SSC CGL, Civil Services',
            'skills_required': 'Analytical Thinking, Attention to Detail, Mathematical Skills, Ethics, Communication'
        },
        {
            'id': 4,
            'stream': 'Commerce',
            'course': 'Bachelor of Business Administration (BBA)',
            'jobs': 'Business Analyst, Marketing Manager, Operations Manager, HR Manager, Entrepreneur',
            'higher_education': 'MBA, PGDM, Ph.D in Management',
            'government_exams': 'Banking Exams, SSC CGL, Civil Services',
            'skills_required': 'Leadership, Communication, Strategic Thinking, Team Management, Decision Making'
        },
        {
            'id': 5,
            'stream': 'Arts',
            'course': 'Bachelor of Arts in Psychology',
            'jobs': 'Psychologist, Counselor, HR Specialist, Social Worker, Researcher',
            'higher_education': 'M.A Psychology, M.Phil, Ph.D in Psychology, Clinical Psychology',
            'government_exams': 'UGC NET, Civil Services, State PSC',
            'skills_required': 'Empathy, Active Listening, Analytical Skills, Patience, Communication'
        },
        {
            'id': 6,
            'stream': 'Arts',
            'course': 'Bachelor of Journalism and Mass Communication',
            'jobs': 'Journalist, News Anchor, Content Writer, PR Executive, Digital Marketer',
            'higher_education': 'M.A Mass Communication, Ph.D in Journalism',
            'government_exams': 'Civil Services, State Information Services',
            'skills_required': 'Writing Skills, Communication, Creativity, Research, Adaptability'
        },
        {
            'id': 7,
            'stream': 'Vocational',
            'course': 'Diploma in Digital Marketing',
            'jobs': 'Digital Marketing Specialist, SEO Expert, Social Media Manager, Content Marketer',
            'higher_education': 'Advanced Certifications, MBA Marketing',
            'government_exams': 'Not Applicable',
            'skills_required': 'Creativity, Analytical Skills, Technical Knowledge, Communication, Adaptability'
        },
        {
            'id': 8,
            'stream': 'Science',
            'course': 'B.Pharmacy',
            'jobs': 'Pharmacist, Drug Inspector, Medical Representative, Research Scientist',
            'higher_education': 'M.Pharmacy, Ph.D in Pharmaceutical Sciences',
            'government_exams': 'GPAT, Drug Inspector Exams, Civil Services',
            'skills_required': 'Attention to Detail, Scientific Knowledge, Ethics, Communication, Analytical Skills'
        }
    ]

@app.route('/')
def index():
    return render_template('index.html')

@app.route('/upload-marksheet')
def upload_marksheet():
    """Dedicated marksheet upload page"""
    return render_template('upload_marksheet.html')

@app.route('/analyze_marksheet', methods=['POST'])
def analyze_marksheet():
    """Analyze uploaded marksheet or manual marks entry"""
    try:
        class_type = request.form.get('class_type')
        board = request.form.get('board')
        
        if not class_type or not board:
            flash('Please fill all required fields', 'error')
            return redirect(url_for('upload_marksheet'))
        
        # Check if file was uploaded
        file = request.files.get('marksheet')
        marks_data = {}
        extraction_method = 'manual'
        
        if file and file.filename != '':
            # Handle file upload
            if allowed_file(file.filename):
                filename = secure_filename(file.filename)
                filepath = os.path.join(app.config['UPLOAD_FOLDER'], filename)
                file.save(filepath)
                
                # Quick OCR attempt with timeout
                print(f"Processing uploaded file: {filepath}")
                
                # Use threading for timeout on Windows
                extraction_result = {'marks': None, 'completed': False}
                
                def ocr_worker():
                    try:
                        extracted_marks = extract_marks_from_image(filepath, class_type)
                        extraction_result['marks'] = extracted_marks
                        extraction_result['completed'] = True
                    except Exception as e:
                        print(f"OCR worker error: {e}")
                        extraction_result['completed'] = True
                
                # Start OCR in a separate thread
                ocr_thread = threading.Thread(target=ocr_worker)
                ocr_thread.daemon = True
                ocr_thread.start()
                
                # Wait for completion or timeout (10 seconds - increased from 5)
                ocr_thread.join(timeout=10)
                
                if extraction_result['completed'] and extraction_result['marks']:
                    # OCR completed successfully
                    marks_data = extraction_result['marks']  # Remove validation step that filters out subjects
                    extraction_method = 'ocr'
                    print(f"Debug - OCR extracted marks: {marks_data}")
                    
                    # Check if we have reasonable number of subjects
                    if len(marks_data) < 2:
                        print(f"Debug - OCR found only {len(marks_data)} subjects, switching to manual")
                        flash('Could not extract enough subjects from the image. Please use manual entry below.', 'warning')
                        return render_template('upload_marksheet.html', show_manual=True, class_type=class_type, board=board)
                else:
                    # OCR failed or timed out
                    if ocr_thread.is_alive():
                        print("OCR processing timed out")
                        flash('Image processing is taking too long. Please use manual entry below for faster results.', 'info')
                    else:
                        print("OCR processing failed")
                        flash('Could not extract marks from the image. Please use manual entry below.', 'warning')
                    
                    return render_template('upload_marksheet.html', show_manual=True, class_type=class_type, board=board)
                    
                # Clean up uploaded file
                try:
                    os.remove(filepath)
                except:
                    pass
                    
            else:
                flash('Invalid file type. Please upload PDF, JPG, or PNG files only.', 'error')
                return redirect(url_for('upload_marksheet'))
        else:
            # Handle manual marks entry
            marks_data = {}
            for k, v in request.form.items():
                if k.startswith('marks_') and v and v.strip():
                    try:
                        # Validate that the value is a number between 0-100
                        mark_value = int(v.strip())
                        if 0 <= mark_value <= 100:
                            marks_data[k] = str(mark_value)
                    except ValueError:
                        continue  # Skip invalid values
            
            print(f"Debug - Raw marks_data from form: {marks_data}")  # Debug output
            
            extraction_method = 'manual'
            
            if not marks_data:
                flash('Please enter valid marks (0-100) for at least one subject', 'error')
                return redirect(url_for('upload_marksheet'))
        
        # Analyze the marks (removed validation step to allow all valid marks)
        print(f"Debug - Marks data before analysis: {marks_data}")  # Debug output
        analysis = analyze_marks(marks_data, class_type)
        analysis['extraction_method'] = extraction_method
        
        # Ensure we have valid analysis results
        if not analysis:
            flash('An error occurred during analysis. Please try again.', 'error')
            return redirect(url_for('upload_marksheet'))
        
        # Check if we have reasonable results - less strict validation
        if analysis.get('percentage', 0) == 0 and not analysis.get('subject_marks'):
            flash('No valid marks found for analysis. Please check your input and ensure marks are between 0-100.', 'error')
            return redirect(url_for('upload_marksheet'))
        
        # Save analysis to database if user is logged in
        if 'user_id' in session:
            try:
                cur = get_cursor()
                cur.execute(
                    "INSERT INTO marksheet_analysis (user_id, class_type, board, marks_data, analysis_result) VALUES (%s, %s, %s, %s, %s)",
                    (session['user_id'], class_type, board, json.dumps(marks_data), json.dumps(analysis))
                )
                mysql.connection.commit()
                cur.close()
            except Exception as e:
                print(f"Error saving analysis: {e}")
        
        # Store analysis results in session for career_paths page
        session['analysis_results'] = {
            'analysis': analysis,
            'class_type': class_type,
            'board': board,
            'extraction_method': extraction_method
        }
        
        print(f"Debug - Storing analysis results in session: {session['analysis_results']}")
        
        # Redirect to career paths page with analysis results
        return redirect(url_for('career_paths'))
                             
    except Exception as e:
        print(f"Error in marksheet analysis: {e}")
        flash('An error occurred while analyzing your marksheet. Please try again.', 'error')
        return redirect(url_for('upload_marksheet'))

@app.route('/quiz', methods=['GET', 'POST'])
def quiz():
    if request.method == 'POST':
        # Process quiz answers
        answers = request.form
        # Calculate results based on answers
        stream, recommended_courses, aptitude_score = calculate_results(answers)
        
        # Save results to database if user is logged in
        if 'user_id' in session:
            try:
                cur = get_cursor()
                cur.execute(
                    "INSERT INTO quiz_results (user_id, stream, recommended_courses, aptitude_score) VALUES (%s, %s, %s, %s)",
                    (session['user_id'], stream, json.dumps(recommended_courses), json.dumps(aptitude_score))
                )
                mysql.connection.commit()
                cur.close()
            except Exception as e:
                print(f"Error saving quiz results: {e}")
        
        return render_template('results.html', 
                              stream=stream, 
                              courses=recommended_courses,
                              scores=aptitude_score)
    
    return render_template('quiz.html')

def calculate_results(answers):
    # Simplified calculation logic
    science_score = 0
    commerce_score = 0
    arts_score = 0
    vocational_score = 0
    
    # Calculate scores based on answers
    for key, value in answers.items():
        if key.startswith('q'):
            if value == 'science':
                science_score += 1
            elif value == 'commerce':
                commerce_score += 1
            elif value == 'arts':
                arts_score += 1
            elif value == 'vocational':
                vocational_score += 1
    
    scores = {
        'science': science_score,
        'commerce': commerce_score,
        'arts': arts_score,
        'vocational': vocational_score
    }
    
    # Determine the stream with highest score
    stream = max(scores, key=scores.get)
    
    # Get recommended courses based on stream
    recommended_courses = get_recommended_courses(stream)
    
    return stream, recommended_courses, scores

def get_recommended_courses(stream):
    # This would come from your database
    courses = {
        'science': ['B.Sc. Physics', 'B.Sc. Chemistry', 'B.Sc. Mathematics', 'B.Sc. Biology', 'B.Tech'],
        'commerce': ['B.Com', 'BBA', 'B.Com (Hons)', 'BA Economics'],
        'arts': ['BA English', 'BA History', 'BA Psychology', 'BA Sociology', 'BA Political Science'],
        'vocational': ['BCA', 'B.Voc', 'Diploma in Digital Marketing', 'Diploma in Web Development']
    }
    return courses.get(stream, [])

@app.route('/colleges')
def colleges():
    # Get location from query parameters or user profile
    location = request.args.get('location')
    
    try:
        cur = get_cursor()
        if location:
            cur.execute("SELECT * FROM colleges WHERE location LIKE %s", (f'%{location}%',))
        else:
            cur.execute("SELECT * FROM colleges")
        
        colleges = cur.fetchall()
        cur.close()
    except Exception as e:
        print(f"Error fetching colleges: {e}")
        colleges = []
    
    return render_template('colleges.html', colleges=colleges)

@app.route('/career_paths')
def career_paths():
    stream = request.args.get('stream')
    
    # Check if we have analysis results from marksheet analysis
    analysis_results = session.get('analysis_results')
    print(f"Debug - Career paths: analysis_results = {analysis_results}")
    
    try:
        cur = get_cursor()
        if stream:
            cur.execute("SELECT * FROM career_paths WHERE stream = %s", (stream,))
        else: 
            cur.execute("SELECT * FROM career_paths")
        
        career_paths_data = cur.fetchall()
        cur.close()
        
        # If no data in database, use default career paths
        if not career_paths_data:
            default_paths = get_default_career_paths()
            if stream:
                # Filter default paths by stream
                career_paths_data = [path for path in default_paths if path['stream'].lower() == stream.lower()]
            else:
                career_paths_data = default_paths
                
    except Exception as e:
        print(f"Error fetching career paths: {e}")
        # Fallback to default data if database error
        default_paths = get_default_career_paths()
        if stream:
            career_paths_data = [path for path in default_paths if path['stream'].lower() == stream.lower()]
        else:
            career_paths_data = default_paths
    
    # Clear analysis results from session after using them
    if analysis_results:
        print(f"Debug - Found analysis results, passing to template")
        session.pop('analysis_results', None)
    
    return render_template('career_paths.html', 
                         career_paths=career_paths_data,
                         analysis_results=analysis_results)

@app.route('/test-db')
def test_db():
    """Test database connection and table existence"""
    try:
        cur = get_cursor()
        
        # Test basic connection
        cur.execute("SELECT 1")
        connection_result = cur.fetchone()
        
        # Check if database exists
        cur.execute("SELECT DATABASE()")
        db_result = cur.fetchone()
        
        # Check if users table exists
        cur.execute("SHOW TABLES LIKE 'users'")
        users_table = cur.fetchone()
        
        # Get table structure if it exists
        table_structure = None
        if users_table:
            cur.execute("DESCRIBE users")
            table_structure = cur.fetchall()
        
        cur.close()
        
        return {
            'connection': 'OK' if connection_result else 'Failed',
            'database': db_result,
            'users_table_exists': bool(users_table),
            'table_structure': table_structure,
            'config': {
                'host': app.config['MYSQL_HOST'],
                'user': app.config['MYSQL_USER'],
                'database': app.config['MYSQL_DB']
            }
        }
        
    except Exception as e:
        return {
            'error': str(e),
            'config': {
                'host': app.config['MYSQL_HOST'],
                'user': app.config['MYSQL_USER'],
                'database': app.config['MYSQL_DB']
            }
        }

@app.route('/register-debug', methods=['POST'])
def register_debug():
    """Debug version of register to identify issues"""
    try:
        # Get form data
        username = request.form.get('username', '').strip()
        email = request.form.get('email', '').strip()
        password = request.form.get('password', '')
        
        print(f"Debug - Received data: username={username}, email={email}, password_len={len(password)}")
        
        # Basic validation
        if not username or not email or not password:
            return {"error": "Missing required fields", "data": {"username": username, "email": email}}
        
        # Test database operations step by step
        cur = get_cursor()
        
        # Check for existing username
        cur.execute("SELECT COUNT(*) as count FROM users WHERE username = %s", (username,))
        username_count = cur.fetchone()['count']
        print(f"Debug - Username check: {username_count} existing users with username '{username}'")
        
        if username_count > 0:
            cur.close()
            return {"error": "Username already exists"}
        
        # Check for existing email
        cur.execute("SELECT COUNT(*) as count FROM users WHERE email = %s", (email,))
        email_count = cur.fetchone()['count']
        print(f"Debug - Email check: {email_count} existing users with email '{email}'")
        
        if email_count > 0:
            cur.close()
            return {"error": "Email already exists"}
        
        # Create password hash
        password_hash = generate_password_hash(password)
        print(f"Debug - Password hash created: {password_hash[:20]}...")
        
        # Insert new user
        insert_query = """
            INSERT INTO users (username, email, password_hash, created_at) 
            VALUES (%s, %s, %s, NOW())
        """
        
        print(f"Debug - Executing insert query")
        cur.execute(insert_query, (username, email, password_hash))
        mysql.connection.commit()
        print(f"Debug - Insert committed")
        
        # Get the new user ID
        cur.execute("SELECT LAST_INSERT_ID() as id")
        result = cur.fetchone()
        user_id = result['id'] if result and 'id' in result else None
        print(f"Debug - New user ID: {user_id}")
        
        cur.close()
        
        if user_id:
            return {
                "success": True, 
                "user_id": user_id, 
                "username": username,
                "message": "Registration successful"
            }
        else:
            return {"error": "Could not retrieve user ID after insertion"}
            
    except Exception as e:
        print(f"Debug - Exception in register_debug: {e}")
        import traceback
        traceback.print_exc()
        return {"error": str(e)}

@app.route('/company/register', methods=['GET', 'POST'])
def company_register():
    if request.method == 'POST':
        try:
            # Get form data
            organization_name = request.form.get('organization_name', '').strip()
            contact_person = request.form.get('contact_person', '').strip()
            phone = request.form.get('phone', '').strip()
            website = request.form.get('website', '').strip()
            username = request.form.get('username', '').strip()
            email = request.form.get('email', '').strip()
            password = request.form.get('password', '')
            confirm_password = request.form.get('confirm_password', '')
            description = request.form.get('description', '').strip()
            
            # Validate input
            if not organization_name or not contact_person or not phone or not username or not email or not password:
                return render_template('company_register.html', error='All required fields must be filled')
            
            if len(username) < 3:
                return render_template('company_register.html', error='Username must be at least 3 characters long')
            
            if len(password) < 6:
                return render_template('company_register.html', error='Password must be at least 6 characters long')
            
            if confirm_password and password != confirm_password:
                return render_template('company_register.html', error='Passwords do not match')
            
            # Validate email format
            import re
            email_pattern = r'^[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}$'
            if not re.match(email_pattern, email):
                return render_template('company_register.html', error='Invalid email format')
            
            # Check if documents were uploaded
            if 'documents' not in request.files:
                return render_template('company_register.html', error='Please upload required documents')
            
            documents = request.files.getlist('documents')
            if not documents or all(f.filename == '' for f in documents):
                return render_template('company_register.html', error='Please upload required documents')
            
            # Test database connection
            try:
                cur = get_cursor()
                
                # Check if user already exists
                cur.execute("SELECT * FROM users WHERE username = %s", (username,))
                if cur.fetchone():
                    cur.close()
                    return render_template('company_register.html', error='Username already exists')
                
                cur.execute("SELECT * FROM users WHERE email = %s", (email,))
                if cur.fetchone():
                    cur.close()
                    return render_template('company_register.html', error='Email already exists')
                
                # Create new user (not approved yet)
                password_hash = generate_password_hash(password)
                
                insert_query = """
                    INSERT INTO users (username, email, password_hash, user_type, approved, 
                                     organization_name, contact_person, phone, website, description, created_at) 
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, NOW())
                """
                
                cur.execute(insert_query, (username, email, password_hash, 'company', False,
                                         organization_name, contact_person, phone, website, description))
                mysql.connection.commit()
                
                # Get the new user ID
                cur.execute("SELECT LAST_INSERT_ID() as id")
                result = cur.fetchone()
                user_id = result['id'] if result and 'id' in result else None
                
                if not user_id:
                    cur.close()
                    return render_template('company_register.html', error='Registration failed. Could not retrieve user ID.')
                
                # Save uploaded documents
                document_paths = []
                for document in documents:
                    if document and document.filename != '':
                        if allowed_file(document.filename):
                            filename = f"{user_id}_company_document_{secure_filename(document.filename)}"
                            filepath = os.path.join(app.config['UPLOAD_FOLDER'], filename)
                            document.save(filepath)
                            document_paths.append(filename)
                        else:
                            cur.close()
                            return render_template('company_register.html', error='Invalid file type. Please upload PDF, JPG, or PNG files only.')
                
                # Create registration request
                documents_json = json.dumps(document_paths)
                request_query = """
                    INSERT INTO registration_requests (user_id, user_type, organization_name, contact_person, 
                                                     phone, email, website, description, documents_submitted, created_at) 
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, NOW())
                """
                cur.execute(request_query, (user_id, 'company', organization_name, contact_person,
                                          phone, email, website, description, documents_json))
                mysql.connection.commit()
                
                cur.close()
                
                flash('Registration request submitted successfully! Please wait for admin approval.', 'success')
                return redirect(url_for('login'))
                
            except Exception as db_error:
                print(f"Database error during company registration: {db_error}")
                error_msg = str(db_error).lower()
                if 'duplicate entry' in error_msg:
                    if 'username' in error_msg:
                        return render_template('company_register.html', error='Username already exists')
                    elif 'email' in error_msg:
                        return render_template('company_register.html', error='Email already exists')
                else:
                    return render_template('company_register.html', error=f'Registration failed: {str(db_error)[:100]}')
                
        except Exception as e:
            print(f"General error during company registration: {e}")
            return render_template('company_register.html', error=f'Registration failed: {str(e)[:100]}')
    
    return render_template('company_register.html')

@app.route('/college/register', methods=['GET', 'POST'])
def college_register():
    if request.method == 'POST':
        try:
            # Get form data
            organization_name = request.form.get('organization_name', '').strip()
            organization_address = request.form.get('organization_address', '').strip()
            contact_person = request.form.get('contact_person', '').strip()
            phone = request.form.get('phone', '').strip()
            username = request.form.get('username', '').strip()
            email = request.form.get('email', '').strip()
            password = request.form.get('password', '')
            confirm_password = request.form.get('confirm_password', '')
            description = request.form.get('description', '').strip()
            
            # Validate input
            if not organization_name or not organization_address or not contact_person or not phone or not username or not email or not password:
                return render_template('college_register.html', error='All required fields must be filled')
            
            if len(username) < 3:
                return render_template('college_register.html', error='Username must be at least 3 characters long')
            
            if len(password) < 6:
                return render_template('college_register.html', error='Password must be at least 6 characters long')
            
            if confirm_password and password != confirm_password:
                return render_template('college_register.html', error='Passwords do not match')
            
            # Validate email format
            import re
            email_pattern = r'^[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}$'
            if not re.match(email_pattern, email):
                return render_template('college_register.html', error='Invalid email format')
            
            # Check if documents were uploaded
            if 'documents' not in request.files:
                return render_template('college_register.html', error='Please upload required documents')
            
            documents = request.files.getlist('documents')
            if not documents or all(f.filename == '' for f in documents):
                return render_template('college_register.html', error='Please upload required documents')
            
            # Test database connection
            try:
                cur = get_cursor()
                
                # Check if user already exists
                cur.execute("SELECT * FROM users WHERE username = %s", (username,))
                if cur.fetchone():
                    cur.close()
                    return render_template('college_register.html', error='Username already exists')
                
                cur.execute("SELECT * FROM users WHERE email = %s", (email,))
                if cur.fetchone():
                    cur.close()
                    return render_template('college_register.html', error='Email already exists')
                
                # Create new user (not approved yet)
                password_hash = generate_password_hash(password)
                
                insert_query = """
                    INSERT INTO users (username, email, password_hash, user_type, approved, 
                                     organization_name, organization_address, contact_person, phone, description, created_at) 
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, NOW())
                """
                
                cur.execute(insert_query, (username, email, password_hash, 'college', False,
                                         organization_name, organization_address, contact_person, phone, description))
                mysql.connection.commit()
                
                # Get the new user ID
                cur.execute("SELECT LAST_INSERT_ID() as id")
                result = cur.fetchone()
                user_id = result['id'] if result and 'id' in result else None
                
                if not user_id:
                    cur.close()
                    return render_template('college_register.html', error='Registration failed. Could not retrieve user ID.')
                
                # Save uploaded documents
                document_paths = []
                for document in documents:
                    if document and document.filename != '':
                        if allowed_file(document.filename):
                            filename = f"{user_id}_college_document_{secure_filename(document.filename)}"
                            filepath = os.path.join(app.config['UPLOAD_FOLDER'], filename)
                            document.save(filepath)
                            document_paths.append(filename)
                        else:
                            cur.close()
                            return render_template('college_register.html', error='Invalid file type. Please upload PDF, JPG, or PNG files only.')
                
                # Create registration request
                documents_json = json.dumps(document_paths)
                request_query = """
                    INSERT INTO registration_requests (user_id, user_type, organization_name, organization_address, 
                                                     contact_person, phone, email, description, documents_submitted, created_at) 
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, NOW())
                """
                cur.execute(request_query, (user_id, 'college', organization_name, organization_address,
                                          contact_person, phone, email, description, documents_json))
                mysql.connection.commit()
                
                cur.close()
                
                flash('Registration request submitted successfully! Please wait for admin approval.', 'success')
                return redirect(url_for('login'))
                
            except Exception as db_error:
                print(f"Database error during college registration: {db_error}")
                error_msg = str(db_error).lower()
                if 'duplicate entry' in error_msg:
                    if 'username' in error_msg:
                        return render_template('college_register.html', error='Username already exists')
                    elif 'email' in error_msg:
                        return render_template('college_register.html', error='Email already exists')
                else:
                    return render_template('college_register.html', error=f'Registration failed: {str(db_error)[:100]}')
                
        except Exception as e:
            print(f"General error during college registration: {e}")
            return render_template('college_register.html', error=f'Registration failed: {str(e)[:100]}')
    
    return render_template('college_register.html')

@app.route('/register', methods=['GET', 'POST'])
def register():
    if request.method == 'POST':
        try:
            username = request.form.get('username', '').strip()
            email = request.form.get('email', '').strip()
            password = request.form.get('password', '')
            confirm_password = request.form.get('confirm_password', '')
            
            # Validate input
            if not username or not email or not password:
                return render_template('register.html', error='All fields are required')
            
            if len(username) < 3:
                return render_template('register.html', error='Username must be at least 3 characters long')
            
            if len(password) < 6:
                return render_template('register.html', error='Password must be at least 6 characters long')
            
            if confirm_password and password != confirm_password:
                return render_template('register.html', error='Passwords do not match')
            
            # Validate email format
            import re
            email_pattern = r'^[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}$'
            if not re.match(email_pattern, email):
                return render_template('register.html', error='Invalid email format')
            
            # Test database connection first
            try:
                cur = get_cursor()
                # Test if users table exists
                cur.execute("SHOW TABLES LIKE 'users'")
                table_exists = cur.fetchone()
                
                if not table_exists:
                    cur.close()
                    return render_template('register.html', error='Database not properly configured. Please run schema.sql first.')
                
                # Check if user already exists
                cur.execute("SELECT * FROM users WHERE username = %s", (username,))
                if cur.fetchone():
                    cur.close()
                    return render_template('register.html', error='Username already exists')
                
                cur.execute("SELECT * FROM users WHERE email = %s", (email,))
                if cur.fetchone():
                    cur.close()
                    return render_template('register.html', error='Email already exists')
                
                # Create new user with explicit column specification
                password_hash = generate_password_hash(password)
                
                # Insert with explicit columns to avoid issues
                insert_query = """
                    INSERT INTO users (username, email, password_hash, created_at) 
                    VALUES (%s, %s, %s, NOW())
                """
                
                print(f"Debug - Attempting to insert user: {username}, {email}")
                cur.execute(insert_query, (username, email, password_hash))
                mysql.connection.commit()
                
                # Get the new user ID
                cur.execute("SELECT LAST_INSERT_ID() as id")
                result = cur.fetchone()
                user_id = result['id'] if result and 'id' in result else None
                
                cur.close()
                
                if user_id:
                    session['user_id'] = user_id
                    session['username'] = username
                    flash('Registration successful! Welcome to Career Advisor!', 'success')
                    print(f"Debug - User {username} registered successfully with ID {user_id}")
                    return redirect(url_for('profile'))
                else:
                    return render_template('register.html', error='Registration failed. Could not retrieve user ID.')
                    
            except Exception as db_error:
                print(f"Database error during registration: {db_error}")
                # More specific database error handling
                error_msg = str(db_error).lower()
                if 'access denied' in error_msg:
                    return render_template('register.html', error='Database connection failed. Please check credentials.')
                elif 'unknown database' in error_msg:
                    return render_template('register.html', error='Database does not exist. Please create the career_advisor database.')
                elif 'table' in error_msg and 'exist' in error_msg:
                    return render_template('register.html', error='Database tables not found. Please run schema.sql.')
                elif 'duplicate entry' in error_msg:
                    if 'username' in error_msg:
                        return render_template('register.html', error='Username already exists')
                    elif 'email' in error_msg:
                        return render_template('register.html', error='Email already exists')
                else:
                    return render_template('register.html', error=f'Database error: {str(db_error)[:100]}')
                
        except Exception as e:
            print(f"General error during registration: {e}")
            return render_template('register.html', error=f'Registration failed: {str(e)[:100]}')
    
    return render_template('register.html')

@app.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        # Safely get form data
        username = request.form.get('username', '')
        password = request.form.get('password', '')
        
        # Check if both username and password are provided
        if not username or not password:
            return render_template('login.html', error='Please enter both username and password')
        
        # Check hardcoded admin credentials first (bypassing database)
        if username == ADMIN_USERNAME and password == ADMIN_PASSWORD:
            session['user_id'] = 'admin'
            session['username'] = username
            session['user_type'] = 'admin'
            return redirect(url_for('admin_dashboard'))
        
        # Database check for all other users
        try:
            cur = get_cursor()
            cur.execute("SELECT * FROM users WHERE username = %s", (username,))
            user = cur.fetchone()
            cur.close()
            
            if user:
                # Check if user is approved (only for company/college users)
                if user['user_type'] in ['company', 'college'] and not user['approved']:
                    return render_template('login.html', error='Your account is pending approval. Please wait for admin approval.')
                
                # Handle password validation more carefully
                if user.get('password_hash'):
                    try:
                        if check_password_hash(user['password_hash'], password):
                            session['user_id'] = user['id']
                            session['username'] = user['username']
                            session['user_type'] = user['user_type']
                            
                            # Redirect based on user type
                            if user['user_type'] == 'admin':
                                return redirect(url_for('admin_dashboard'))
                            elif user['user_type'] == 'company':
                                return redirect(url_for('company_dashboard'))
                            elif user['user_type'] == 'college':
                                return redirect(url_for('college_dashboard'))
                            else:
                                return redirect(url_for('profile'))
                    except Exception as hash_error:
                        print(f"Password hash validation error: {hash_error}")
                        # Continue to show invalid credentials error
                
                # If we reach here, credentials are invalid
                return render_template('login.html', error='Invalid username or password')
            else:
                return render_template('login.html', error='Invalid username or password')
        except Exception as e:
            print(f"Error during login: {e}")
            # Even if database fails, we can still check hardcoded admin credentials
            if username == ADMIN_USERNAME and password == ADMIN_PASSWORD:
                session['user_id'] = 'admin'
                session['username'] = username
                session['user_type'] = 'admin'
                return redirect(url_for('admin_dashboard'))
            return render_template('login.html', error='An error occurred during login. Please try again.')
    
    return render_template('login.html')

@app.route('/company/dashboard')
def company_dashboard():
    if 'user_id' not in session or session.get('user_type') != 'company':
        return redirect(url_for('login'))
    
    # Check if company user is approved
    if not is_user_approved(session['user_id']):
        return render_template('login.html', error='Your account is pending approval. Please wait for admin approval.')
    
    try:
        cur = get_cursor()
        cur.execute("SELECT * FROM users WHERE id = %s", (session['user_id'],))
        user = cur.fetchone()
        cur.close()
        
        return render_template('company_dashboard.html', user=user)
    except Exception as e:
        print(f"Error fetching company dashboard: {e}")
        return redirect(url_for('login'))

@app.route('/college/dashboard')
def college_dashboard():
    if 'user_id' not in session or session.get('user_type') != 'college':
        return redirect(url_for('login'))
    
    # Check if college user is approved
    if not is_user_approved(session['user_id']):
        return render_template('login.html', error='Your account is pending approval. Please wait for admin approval.')
    
    try:
        cur = get_cursor()
        cur.execute("SELECT * FROM users WHERE id = %s", (session['user_id'],))
        user = cur.fetchone()
        cur.close()
        
        return render_template('college_dashboard.html', user=user)
    except Exception as e:
        print(f"Error fetching college dashboard: {e}")
        return redirect(url_for('login'))

def is_user_approved(user_id):
    """Check if a user is approved"""
    try:
        cur = get_cursor()
        cur.execute("SELECT approved FROM users WHERE id = %s", (user_id,))
        user = cur.fetchone()
        cur.close()
        return user['approved'] if user else False
    except Exception as e:
        print(f"Error checking user approval status: {e}")
        return False

@app.route('/profile', methods=['GET', 'POST'])
def profile():
    if 'user_id' not in session:
        return redirect(url_for('login'))
    
    try:
        cur = get_cursor()
        cur.execute("SELECT * FROM users WHERE id = %s", (session['user_id'],))
        user = cur.fetchone()
        
        if request.method == 'POST':
            age = request.form.get('age')
            gender = request.form.get('gender')
            current_education = request.form.get('current_education')
            interests = request.form.get('interests')
            stream = request.form.get('stream')
            
            cur.execute(
                "UPDATE users SET age = %s, gender = %s, current_education = %s, interests = %s, stream = %s WHERE id = %s",
                (age, gender, current_education, interests, stream, session['user_id'])
            )
            mysql.connection.commit()
            cur.close()
            
            flash('Profile updated successfully!', 'success')
            return redirect(url_for('profile'))
        
        cur.close()
        return render_template('profile.html', user=user)
    except Exception as e:
        print(f"Error fetching profile: {e}")
        return redirect(url_for('login'))

@app.route('/logout')
def logout():
    session.clear()
    return redirect(url_for('index'))

@app.route('/admin/login', methods=['GET', 'POST'])
def admin_login():
    if request.method == 'POST':
        # Safely get form data
        username = request.form.get('username', '')
        password = request.form.get('password', '')
        
        # Check if both username and password are provided
        if not username or not password:
            return render_template('admin_login.html', error='Please enter both username and password')
        
        # Check hardcoded admin credentials first
        if username == ADMIN_USERNAME and password == ADMIN_PASSWORD:
            session['user_id'] = 'admin'
            session['username'] = username
            session['user_type'] = 'admin'
            return redirect(url_for('admin_dashboard'))
        
        # Fallback to database check
        try:
            cur = get_cursor()
            cur.execute("SELECT * FROM users WHERE username = %s AND user_type = 'admin'", (username,))
            user = cur.fetchone()
            cur.close()
            
            if user and check_password_hash(user['password_hash'], password):
                session['user_id'] = user['id']
                session['username'] = user['username']
                session['user_type'] = user['user_type']
                return redirect(url_for('admin_dashboard'))
            else:
                return render_template('admin_login.html', error='Invalid admin credentials')
        except Exception as e:
            print(f"Error during admin login: {e}")
            return render_template('admin_login.html', error='An error occurred during login')
    
    return render_template('admin_login.html')

@app.route('/admin/dashboard')
def admin_dashboard():
    if 'user_id' not in session or session.get('user_type') != 'admin':
        return redirect(url_for('admin_login'))
    
    # Fetch real data from database for both hardcoded and database admin users
    try:
        cur = get_cursor()
        
        # Get pending registration requests
        cur.execute("""
            SELECT rr.*, u.username 
            FROM registration_requests rr 
            JOIN users u ON rr.user_id = u.id 
            WHERE rr.status = 'pending' 
            ORDER BY rr.created_at DESC
        """)
        pending_requests = cur.fetchall()
        
        # Get recent approvals/rejections
        cur.execute("""
            SELECT rr.*, u.username, admin.username as reviewed_by_name
            FROM registration_requests rr 
            JOIN users u ON rr.user_id = u.id 
            LEFT JOIN users admin ON rr.reviewed_by = admin.id
            WHERE rr.status IN ('approved', 'rejected')
            ORDER BY rr.reviewed_at DESC 
            LIMIT 10
        """)
        recent_activities = cur.fetchall()
        
        cur.close()
        
        return render_template('admin_dashboard.html', 
                             pending_requests=pending_requests,
                             recent_activities=recent_activities)
    except Exception as e:
        print(f"Error fetching admin dashboard: {e}")
        # Even if database fails, show empty dashboard
        return render_template('admin_dashboard.html', 
                             pending_requests=[],
                             recent_activities=[])

@app.route('/admin/request/<int:request_id>/approve', methods=['POST'])
def admin_approve_request(request_id):
    if 'user_id' not in session or session.get('user_type') != 'admin':
        return jsonify({'error': 'Unauthorized'}), 403
    
    # Handle both hardcoded and database admin users
    # For hardcoded admin, find the actual admin user ID in the database
    if session.get('user_id') == 'admin':
        try:
            cur = get_cursor()
            cur.execute("SELECT id FROM users WHERE user_type = 'admin' AND username = 'admin' LIMIT 1")
            admin_user = cur.fetchone()
            admin_user_id = admin_user['id'] if admin_user else 9  # Default to 9 (our known admin ID) if not found
            cur.close()
        except:
            admin_user_id = 9  # Fallback to known admin ID
    else:
        admin_user_id = session.get('user_id')
    
    # Database approval for all admin users
    try:
        cur = get_cursor()
        
        # Get the registration request
        cur.execute("SELECT * FROM registration_requests WHERE id = %s", (request_id,))
        request_data = cur.fetchone()
        
        if not request_data:
            cur.close()
            return jsonify({'error': 'Request not found'}), 404
        
        # Update the registration request status
        cur.execute("""
            UPDATE registration_requests 
            SET status = 'approved', reviewed_by = %s, reviewed_at = NOW()
            WHERE id = %s
        """, (admin_user_id, request_id))
        
        # Update the user to approved
        cur.execute("""
            UPDATE users 
            SET approved = TRUE, approval_date = NOW(), approved_by = %s
            WHERE id = %s
        """, (admin_user_id, request_data['user_id']))
        
        mysql.connection.commit()
        
        # Create notification for the user
        notification_message = f"Your {request_data['user_type']} registration has been approved! You can now login to your account."
        cur.execute("""
            INSERT INTO notifications (user_id, message, type, created_at)
            VALUES (%s, %s, 'approval', NOW())
        """, (request_data['user_id'], notification_message))
        
        mysql.connection.commit()
        cur.close()
        
        return jsonify({'success': True, 'message': 'Request approved successfully'})
    except Exception as e:
        print(f"Error approving request: {e}")
        return jsonify({'error': 'An error occurred while approving the request'}), 500

@app.route('/admin/request/<int:request_id>/reject', methods=['POST'])
def admin_reject_request(request_id):
    if 'user_id' not in session or session.get('user_type') != 'admin':
        return jsonify({'error': 'Unauthorized'}), 403
    
    # Handle both hardcoded and database admin users
    # For hardcoded admin, find the actual admin user ID in the database
    if session.get('user_id') == 'admin':
        try:
            cur = get_cursor()
            cur.execute("SELECT id FROM users WHERE user_type = 'admin' AND username = 'admin' LIMIT 1")
            admin_user = cur.fetchone()
            admin_user_id = admin_user['id'] if admin_user else 9  # Default to 9 (our known admin ID) if not found
            cur.close()
        except:
            admin_user_id = 9  # Fallback to known admin ID
    else:
        admin_user_id = session.get('user_id')
    
    # Database rejection for all admin users
    try:
        remarks = request.json.get('remarks', '')
        
        cur = get_cursor()
        
        # Get the registration request
        cur.execute("SELECT * FROM registration_requests WHERE id = %s", (request_id,))
        request_data = cur.fetchone()
        
        if not request_data:
            cur.close()
            return jsonify({'error': 'Request not found'}), 404
        
        # Update the registration request status
        cur.execute("""
            UPDATE registration_requests 
            SET status = 'rejected', reviewed_by = %s, reviewed_at = NOW(), remarks = %s
            WHERE id = %s
        """, (admin_user_id, remarks, request_id))
        
        # Note: We don't delete the user account, just keep it unapproved
        # Create notification for the user
        rejection_reason = f"Reason: {remarks}" if remarks else "No reason provided"
        notification_message = f"Your {request_data['user_type']} registration has been rejected. {rejection_reason}"
        cur.execute("""
            INSERT INTO notifications (user_id, message, type, created_at)
            VALUES (%s, %s, 'rejection', NOW())
        """, (request_data['user_id'], notification_message))
        
        mysql.connection.commit()
        cur.close()
        
        return jsonify({'success': True, 'message': 'Request rejected successfully'})
    except Exception as e:
        print(f"Error rejecting request: {e}")
        return jsonify({'error': 'An error occurred while rejecting the request'}), 500

        cur.close()
        
        return jsonify({'success': True, 'message': 'Request rejected successfully'})
    except Exception as e:
        print(f"Error rejecting request: {e}")
        return jsonify({'error': 'An error occurred while rejecting the request'}), 500

@app.route('/admin/notifications')
def admin_notifications():
    if 'user_id' not in session or session.get('user_type') != 'admin':
        return redirect(url_for('admin_login'))
    
    try:
        cur = get_cursor()
        cur.execute("""
            SELECT n.*, u.username, u.user_type 
            FROM notifications n
            JOIN users u ON n.user_id = u.id
            WHERE n.is_read = FALSE
            ORDER BY n.created_at DESC
        """)
        notifications = cur.fetchall()
        cur.close()
        
        return jsonify({'notifications': notifications})
    except Exception as e:
        print(f"Error fetching notifications: {e}")
        return jsonify({'error': 'An error occurred while fetching notifications'}), 500

@app.route('/notifications')
def user_notifications():
    if 'user_id' not in session:
        return redirect(url_for('login'))
    
    try:
        cur = get_cursor()
        cur.execute("""
            SELECT * FROM notifications 
            WHERE user_id = %s 
            ORDER BY created_at DESC 
            LIMIT 10
        """, (session['user_id'],))
        notifications = cur.fetchall()
        
        # Mark notifications as read
        cur.execute("""
            UPDATE notifications 
            SET is_read = TRUE 
            WHERE user_id = %s AND is_read = FALSE
        """, (session['user_id'],))
        
        mysql.connection.commit()
        cur.close()
        
        return render_template('notifications.html', notifications=notifications)
    except Exception as e:
        print(f"Error fetching notifications: {e}")
        return redirect(url_for('profile'))

@app.route('/api/notifications/unread')
def unread_notifications():
    if 'user_id' not in session:
        return jsonify({'count': 0})
    
    try:
        cur = get_cursor()
        cur.execute("""
            SELECT COUNT(*) as count FROM notifications 
            WHERE user_id = %s AND is_read = FALSE
        """, (session['user_id'],))
        result = cur.fetchone()
        cur.close()
        
        return jsonify({'count': result['count'] if result else 0})
    except Exception as e:
        print(f"Error fetching unread notifications: {e}")
        return jsonify({'count': 0})

if __name__ == '__main__':
    app.run(debug=True)