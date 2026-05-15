# Bank Statement Analysis

We use fitz (PyMuPDF) and Pandas to extract and analyze data from bank statements. The code reads a PDF file, extracts the text and tables, and then processes the data to create a structured DataFrame for further analysis.

# Telebirr Statements

## Estimating Costs

Let's assume that we were to use the Claude API to extract data from the Telebirr statements. We use a simple model like _claude-haiku_ (which is a smaller and cheaper version of the GPT-4 model). The cost of this model is **0.4 / 1.6 USD** per 1M tokens (input / output). Now, let's do some maths: The images of the statements, when cropped to only the important regions, have a resolution of 1150 x 1520 pixels. We will later study whether we can use a smaller resolution to reduce the number of tokens. For now, let's assume that we need to use the full resolution. Typically, the rule of thumb for estimating number of tokens from images is the formula `num_tokens = (width * height) / 750`. Using this formula, we can estimate the number of tokens for our images:

```
num_tokens = (1150 * 1520) / 750 = 2320
```

Now, let's assume that, together with the image, we need to append a textual prompt of 180 tokens. That brings the total input size to 2500 tokens. Given these two, we want the output to be a structured JSON with the extracted data. Since these images tend to have around 30 transactions of the kind:

```json
{
  "receipt_no": "DC32D8NS0A",
  "date_time": "03-03-2026 09:56",
  "transaction_type": "Transfer to Bank",
  "transaction_amount": -3384.0,
  "charge": -9.0,
  "total_amount": -3393.0,
  "entry": "Debited",
  "remark": "Transfer to Bank (1000468140393 - Mr Fayera Olana Firisa)"
}
```

we estimate (using ChatGPT) that the output will be around 2500 tokens as well. The total cost for processing one statement would be:

```cost = input_tokens * cost_input + output_tokens * cost_output
cost = 2500 * 0.4 / 1e6 + 2500 * 1.6 / 1e6
cost = 0.001 USD
```

This means that, if we were to process 50 statements each year (around 4 images per month), the total cost would be in the order of 50 x 0.001 = 0.05 USD per year, which is negligible.

Actually incurred costs are higher. We have done 10 tests with the _claude-haiku-4-5_ model, which has a cost of 1 / 5 USD per MTok (input / output) and the credit usage came to around 0.05 USD (so a 5x increase compared to the estimation).

# JUNK APPROACHES

## OCR for Telebirr images

We use the img2table (which requires, in this case, to have TesseractOCR installed) to extract tables from images of Telebirr statements. The code reads an image (JPG), extracts tables, and uses OCR to convert the image data into text for analysis.

In the beginning, we tried to keep things as simple as possible, and not depend on third-parties to process the images (mainly, try not to rely on LLMs to extract the data). We tried to use TesseractOCR, which is a popular open-source OCR engine. However, we found that it was not able to accurately extract the data from the Telebirr statements, especially when the images were of low quality or had complex layouts. The results were often inconsistent and required a lot of manual cleaning and correction.

To install TesseractOCR, you can follow the instructions for your operating system:

- For Linux: `sudo apt-get update && sudo apt-get install -y tesseract-ocr tesseract-ocr-eng`
- For macOS: `brew install tesseract` and `brew install tesseract-lang`
- For Windows: Download the installer from [UB Manheim](https://github.com/UB-Mannheim/tesseract/wiki) and follow the instructions. We recommend installing the _tesseract-ocr-w64-setup-5.3.3.20231005.exe_ version (stable for 64-bit Windows). During the installations, there are some crucial steps that must be followed:
  - Select the language packs you want to install (at least English, but you can also select other languages if needed).
  - Note the install directory (e.g., `C:\Program Files\Tesseract-OCR`) as you will need to add it to your system's PATH environment variable.
  - Set the Environment Variables:
    - Open the Start Menu and search for "Environment Variables".
    - Under System Variables, find the "Path" variable, click "Edit", "New", and add the path to the Tesseract OCR installation directory (e.g., `C:\Program Files\Tesseract-OCR`).
    - Create a new system variable named `TESSDATA_PREFIX` and set its value to the Tesseract OCR installation directory (e.g., `C:\Program Files\Tesseract-OCR\tessdata`).
    - Click "OK" to save the changes and close all dialog boxes.
- After installation, you can verify that Tesseract OCR is installed correctly by opening a command prompt and typing `tesseract --version`. You should see the version information if it is installed properly.

Additionally, in Windows sometimes _pytesseract_ (the Python wrapper for Tesseract) may not find the Tesseract executable. In that case, you can specify the path to the Tesseract executable in your Python code as follows:

```python
import pytesseract
pytesseract.pytesseract.tesseract_cmd = r'C:\Program Files\Tesseract-OCR\tesseract.exe'
```

And in _img2table_, you can specify the path to the Tesseract executable when initializing the OCR engine:

```python
from img2table.ocr import TesseractOCR
ocr = TesseractOCR(n_threads=1, lang="eng", tessdata_dir=r'C:\Program Files\Tesseract-OCR\tessdata')
```
