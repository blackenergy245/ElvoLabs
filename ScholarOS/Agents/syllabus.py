from langchain_text_splitters import RecursiveCharacterTextSplitter
from langchain_huggingface import HuggingFaceEmbeddings
from langchain_community.document_loaders import PyMuPDFLoader
from langchain_community.vectorstores import Chroma
from dotenv import load_dotenv

load_dotenv()

embed = HuggingFaceEmbeddings("sentence-transformers/all-MiniLM-L6-v2")
doc_inp = input("Enter the files name of the pdf u want to share: ")
loader = PyMuPDFLoader(doc_inp)
doc = loader.load()
splitter = RecursiveCharacterTextSplitter(
    chunk_size = 850,
    chunk_overlap = 120
)
chunks = splitter.split_documents(doc)

db = Chroma.from_documents(
    documents=chunks,
    embedding=embed,
    persist_directory="SyllabusDB"
)