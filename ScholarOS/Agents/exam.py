from langchain_community.vectorstores import Chroma
from langchain_huggingface.embeddings import HuggingFaceEmbeddings
from dotenv import load_dotenv
from  langchain_community.document_loaders import PyMuPDFLoader
from langchain_text_splitters import RecursiveCharacterTextSplitter

load_dotenv()
embed = HuggingFaceEmbeddings("sentence-transformers/all-MiniLM-L6-v2")

docs = []
number = int(input("How many exams do u want to upload?: "))
for i in range(number):
    doc = input("Enter the file name: ")
    doc_load = PyMuPDFLoader(doc).load()
    docs.extend(doc_load)
splitter = RecursiveCharacterTextSplitter(
    chunk_size = 750,
    chunk_overlap = 100
)
chunks = splitter.split_documents(docs)

db = Chroma.from_documents(
    embedding=embed,
    documents=chunks,
    persist_directory="ExamDB"
)